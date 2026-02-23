from __future__ import annotations

import json
import math
import re
import threading
import time
import traceback
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any
from uuid import UUID

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import close_old_connections
from django.utils import timezone
from openai import OpenAI

from apps.runs.models import AnalysisRun
from apps.runs.class_understanding_score import compute_class_understanding_score
from apps.ingestion.fixtures import fixture_assessment
from apps.ingestion.pdf import extract_student_submission_from_pdf
from apps.ingestion.sample_pdf import generate_sample_pdf_bytes_for_student
from apps.reports.formatting import build_markdown_report, run_consistency_check


def _append_trace(run: AnalysisRun, agent: str, status: str, summary: str) -> None:
    trace = list(run.trace or [])
    trace.append(
        {
            "agent": agent,
            "status": status,
            "started_at": timezone.now().isoformat(),
            "ended_at": timezone.now().isoformat(),
            "summary": summary,
        }
    )
    run.trace = trace


def _base_analysis_state() -> dict[str, Any]:
    return {
        "answer_evaluations": [],
        "question_summaries": [],
        "student_understanding_scores": [],
        "class_snapshot": {},
        "misconception_clusters": [],
        "evidence_map": [],
        "severity_estimates": [],
        "student_groups": [],
        "student_clusters": [],
        "primary_misconception": None,
        "teacher_action_plan": [],
        "suggested_reteaching_strategy": None,
        "recovery_activity": None,
    }


def _base_document_state() -> dict[str, Any]:
    return {
        "page_count": 0,
        "document_pages": [],
        "raw_extraction": None,
        "extraction_confidence": None,
        "needs_review": True,
    }


def _create_run(subject: str, class_name: str, learning_objective: str, *, pdf_filename: str, source_files: list[str]) -> AnalysisRun:
    return AnalysisRun.objects.create(
        subject=subject,
        class_name=class_name,
        learning_objective=learning_objective,
        pdf_filename=pdf_filename,
        source_files=source_files,
        document=_base_document_state(),
        assessment={},
        analysis=_base_analysis_state(),
        review={"review_notes": [], "final_report": None},
        trace=[],
        errors=[],
        status=AnalysisRun.Status.PENDING,
    )


def _merge_submissions(submissions: list[dict[str, Any]]) -> dict[str, Any]:
    if not submissions:
        return fixture_assessment()
    base = submissions[0]["assessment"]
    questions = base["questions"]
    merged_students = []
    merged_answers = []
    for index, submission in enumerate(submissions, start=1):
        student_name = submission["assessment"]["students"][0]["display_name"]
        student_id = f"s{index}"
        merged_students.append({"id": student_id, "display_name": student_name})
        for answer in submission["assessment"]["answer_matrix"]:
            merged_answers.append(
                {
                    "student_id": student_id,
                    "question_id": answer["question_id"],
                    "answer_text": answer["answer_text"],
                    "extraction_confidence": answer["extraction_confidence"],
                }
            )
    return {
        "title": base.get("title", "Verifica sulle frazioni"),
        "subject": base.get("subject", "Matematica"),
        "class_name": base.get("class_name", "1A"),
        "learning_objective": base.get("learning_objective", "Comprendere le frazioni equivalenti"),
        "questions": questions,
        "students": merged_students,
        "answer_matrix": merged_answers,
    }


def _evaluation_score(value: str) -> int:
    if value == "correct":
        return 1
    if value == "partial":
        return 0
    return -1


def _simulate_progress(run: AnalysisRun, agent: str, status: str, progress: int, summary: str) -> None:
    run.current_agent = agent
    run.status = status
    run.progress = progress
    _append_trace(run, agent, status, summary)
    run.save(update_fields=["current_agent", "status", "progress", "trace", "updated_at"])


ANSWER_EVALUATION_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "correctness": {"type": "string", "enum": ["correct", "incorrect", "unclear"]},
        "reasoning_type": {
            "type": "string",
            "enum": ["correct reasoning", "superficial", "misconception", "confused / incomplete", "guessing"],
        },
        "misconception_type": {"type": ["string", "null"]},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
    },
    "required": ["correctness", "reasoning_type", "misconception_type", "confidence"],
}


AGENT_MODEL = "gpt-4o-mini"

MISCONCEPTION_TAXONOMY = {
    "compare_absolute_numbers": {
        "italian": "Confronta i numeri assoluti invece del rapporto",
        "description": "Lo studente guarda i numeri della frazione come valori separati invece del rapporto parte-tutto.",
        "severity_weight": 3,
    },
    "superficial_no_reasoning": {
        "italian": "Risposta corretta ma senza ragionamento",
        "description": "La risposta è corretta, ma manca una giustificazione concettuale sufficiente.",
        "severity_weight": 1,
    },
    "confused_low_confidence": {
        "italian": "Comprensione incerta",
        "description": "Il ragionamento è incompleto, esitante o poco coerente.",
        "severity_weight": 2,
    },
    "incorrect_procedural": {
        "italian": "Ragionamento procedurale errato",
        "description": "Lo studente applica una procedura non adatta o la usa in modo scorretto.",
        "severity_weight": 3,
    },
    "weak_fraction_definition": {
        "italian": "Definizione concettuale debole della frazione",
        "description": "La frazione viene descritta in modo parziale, senza il significato di parte di un intero.",
        "severity_weight": 2,
    },
    "cannot_visualize_fraction": {
        "italian": "Non sa rappresentare la frazione in modo visivo",
        "description": "Lo studente fatica a collegare il simbolo alla rappresentazione grafica o concreta.",
        "severity_weight": 2,
    },
    "mixed_inconsistent": {
        "italian": "Ragionamento misto o incoerente",
        "description": "Le risposte alternano idee corrette e scorrette senza un quadro stabile.",
        "severity_weight": 2,
    },
}

ANSWER_REASONING_LABELS = {
    "correct reasoning": "ragionamento corretto",
    "superficial": "superficiale",
    "misconception": "errore concettuale",
    "confused / incomplete": "comprensione incerta",
    "guessing": "tentativo casuale",
}

FIXED_STUDENT_GROUPS = (
    ("strong", "Comprensione solida"),
    ("superficial", "Comprensione superficiale"),
    ("misconception", "Errore concettuale"),
    ("confused", "Comprensione incerta"),
)

UNIVERSAL_ERROR_TYPES = {
    "concept_confusion": "Confusione tra concetti",
    "mechanical_application": "Applicazione meccanica",
    "incomplete_reasoning": "Ragionamento incompleto",
    "procedural_error": "Errore procedurale",
    "wrong_mental_model": "Modello mentale errato",
}

MISCONCEPTION_TO_ERROR_TYPE = {
    "compare_absolute_numbers": "concept_confusion",
    "superficial_no_reasoning": "mechanical_application",
    "confused_low_confidence": "incomplete_reasoning",
    "incorrect_procedural": "procedural_error",
    "weak_fraction_definition": "wrong_mental_model",
    "cannot_visualize_fraction": "wrong_mental_model",
    "mixed_inconsistent": "incomplete_reasoning",
}

UNIVERSAL_INTERVENTION_PLAYBOOK = {
    "concept_confusion": {
        "title": "Differenziazione esplicita dei concetti",
        "objective": "Far distinguere in modo stabile due concetti che gli studenti trattano come equivalenti.",
        "steps": [
            {
                "instruction": "Presenta due esempi molto simili e chiedi di classificarli in due categorie diverse.",
                "prompt": "Quale criterio usi per separarli, non per descriverli?",
            },
            {
                "instruction": "Costruisci una tabella \"stesso / diverso\" con differenze esplicite definite dagli studenti.",
                "prompt": "Quale parola cambia il significato tra i due casi?",
            },
            {
                "instruction": "Fai risolvere una coppia di casi in contrasto e chiedi una giustificazione in una frase.",
                "prompt": "Perche la stessa regola non funziona in entrambi i casi?",
            },
        ],
        "teacher_questions": [
            "Quale criterio separa i due concetti?",
            "Cosa cambierebbe se invertissi il criterio?",
            "Come riconosci un caso limite?",
        ],
        "key_question": "Qual e il confine decisionale che separa i due concetti?",
        "what_to_observe": [
            "Gli studenti usano criteri stabili invece di parole vaghe.",
            "La classificazione resta coerente anche in casi simili.",
            "La spiegazione include confronto esplicito, non solo etichette.",
        ],
        "typical_error_to_correct": "Scambiare concetti perche condividono una caratteristica superficiale.",
    },
    "mechanical_application": {
        "title": "Da regola ripetuta a scelta consapevole",
        "objective": "Passare dall'esecuzione automatica alla scelta motivata della strategia.",
        "steps": [
            {
                "instruction": "Proponi tre casi: uno adatto alla procedura abituale, uno ambiguo e uno non adatto.",
                "prompt": "In quale caso useresti la procedura e in quale no?",
            },
            {
                "instruction": "Richiedi una decisione prima dell'esecuzione: scelta, motivo, previsione dell'esito.",
                "prompt": "Quale indizio ti fa scegliere questa strada?",
            },
            {
                "instruction": "Confronta due strategie possibili e fai valutare vantaggi, limiti e rischi.",
                "prompt": "Quando la tua strategia smette di funzionare?",
            },
        ],
        "teacher_questions": [
            "Perche scegli questa procedura qui?",
            "Quale segnale ti direbbe di cambiare strategia?",
            "Come verifichi che la scelta fosse adatta?",
        ],
        "key_question": "Quale criterio usi per decidere la strategia prima di applicarla?",
        "what_to_observe": [
            "La scelta della procedura viene motivata prima del calcolo o dell'esecuzione.",
            "Gli studenti sanno dire quando una regola non e trasferibile.",
            "Le giustificazioni fanno riferimento a condizioni, non a memoria meccanica.",
        ],
        "typical_error_to_correct": "Applicare sempre la stessa regola senza verificare se il contesto lo richiede.",
    },
    "incomplete_reasoning": {
        "title": "Completare la catena logica",
        "objective": "Rendere espliciti i passaggi mancanti tra intuizione iniziale e conclusione finale.",
        "steps": [
            {
                "instruction": "Fornisci una soluzione incompleta e chiedi di individuare il primo salto logico.",
                "prompt": "Quale passaggio manca per rendere valida la conclusione?",
            },
            {
                "instruction": "Usa uno schema a tre blocchi: dato, trasformazione, conclusione.",
                "prompt": "Quale evidenza collega questo blocco al successivo?",
            },
            {
                "instruction": "Chiedi revisione tra pari con check-list dei passaggi obbligatori.",
                "prompt": "Dove il ragionamento diventa implicito invece che esplicito?",
            },
        ],
        "teacher_questions": [
            "Quale passaggio manca qui?",
            "Da quale evidenza ricavi questa conclusione?",
            "Come giustifichi il passaggio intermedio?",
        ],
        "key_question": "Qual e il passaggio minimo necessario per rendere completo il ragionamento?",
        "what_to_observe": [
            "Gli studenti esplicitano i passaggi intermedi senza saltare.",
            "Le conclusioni sono ancorate a evidenze dichiarate.",
            "Diminuiscono risposte intuitive non giustificate.",
        ],
        "typical_error_to_correct": "Arrivare alla risposta corretta o plausibile senza catena logica verificabile.",
    },
    "procedural_error": {
        "title": "Debug della procedura",
        "objective": "Correggere sequenza, ordine e controllo dei passaggi procedurali.",
        "steps": [
            {
                "instruction": "Mostra una procedura con un errore nascosto e chiedi di localizzarlo.",
                "prompt": "In quale passaggio l'algoritmo smette di essere valido?",
            },
            {
                "instruction": "Ricostruisci la sequenza corretta con carte-passaggio da ordinare.",
                "prompt": "Perche questo passaggio deve venire prima dell'altro?",
            },
            {
                "instruction": "Introduci un checkpoint di auto-controllo dopo ogni passaggio critico.",
                "prompt": "Quale verifica rapida conferma che il passaggio e corretto?",
            },
        ],
        "teacher_questions": [
            "Dove nasce l'errore: input, trasformazione o controllo?",
            "Quale passaggio e stato invertito o omesso?",
            "Quale controllo finale intercetta l'errore prima della risposta?",
        ],
        "key_question": "Quale passaggio procedurale genera l'errore e quale controllo lo previene?",
        "what_to_observe": [
            "Gli studenti riconoscono il punto esatto in cui la procedura devia.",
            "La sequenza dei passaggi viene rispettata con coerenza.",
            "Compare un controllo sistematico, non occasionale.",
        ],
        "typical_error_to_correct": "Eseguire passaggi fuori ordine o senza checkpoint di verifica.",
    },
    "wrong_mental_model": {
        "title": "Ricostruzione del modello mentale",
        "objective": "Sostituire una rappresentazione interna non funzionale con un modello piu accurato.",
        "steps": [
            {
                "instruction": "Elicita il modello attuale con una spiegazione rapida o uno schema personale.",
                "prompt": "Come funziona, secondo te, questo sistema?",
            },
            {
                "instruction": "Metti il modello sotto stress con un controesempio che ne mostra il limite.",
                "prompt": "Quale previsione del tuo modello non regge in questo caso?",
            },
            {
                "instruction": "Co-costruisci un nuovo modello operativo con regole di validita esplicite.",
                "prompt": "Quale nuova regola descrive meglio tutti i casi osservati?",
            },
        ],
        "teacher_questions": [
            "Quale immagine mentale stai usando?",
            "Quale fatto la mette in crisi?",
            "Come riformuli il modello dopo la prova contraria?",
        ],
        "key_question": "Quale modello spiega tutti i casi senza contraddizioni?",
        "what_to_observe": [
            "Gli studenti rendono visibile il modello che guidava le scelte.",
            "Accettano revisione del modello davanti a evidenze contrarie.",
            "Usano il nuovo modello in casi nuovi, non solo in quello discusso.",
        ],
        "typical_error_to_correct": "Mantenere una rappresentazione intuitiva iniziale anche quando produce contraddizioni.",
    },
}


def _taxonomy_label(key: str | None) -> str | None:
    if key is None:
        return None
    return MISCONCEPTION_TAXONOMY.get(key, {}).get("italian", key)


def _normalize_misconception_key(value: str | None) -> str | None:
    if not value:
        return None
    normalized = _normalize_text(value)
    if normalized in MISCONCEPTION_TAXONOMY:
        return normalized
    if any(token in normalized for token in ["numeri assoluti", "absolute", "ratio", "rapporto", "sopra e sotto", "numeratore", "denominatore"]):
        return "compare_absolute_numbers"
    if any(token in normalized for token in ["superficial", "senza ragionamento", "no reasoning", "risposta corretta", "corretta ma"]):
        return "superficial_no_reasoning"
    if any(token in normalized for token in ["incerta", "uncertain", "confused", "confus", "esitante", "low confidence"]):
        return "confused_low_confidence"
    if any(token in normalized for token in ["procedur", "procedural", "procedura", "calcolo", "operazion"]):
        return "incorrect_procedural"
    if any(token in normalized for token in ["definiz", "definition", "parte di un intero", "intero", "significato"]):
        return "weak_fraction_definition"
    if any(token in normalized for token in ["visual", "visuale", "rappresent", "diseg", "modello", "area"]):
        return "cannot_visualize_fraction"
    if any(token in normalized for token in ["mixed", "misto", "incoer", "inconsistent", "variabile"]):
        return "mixed_inconsistent"
    return None


def _misconception_labels_it(keys: list[str]) -> list[str]:
    return [_taxonomy_label(key) for key in keys if _taxonomy_label(key)]


def _clean_label(value: str | None, fallback: str) -> str:
    if not value:
        return fallback
    cleaned = value.strip()
    if cleaned in {"Errore concettuale dominante", "Ragionamento misto o incoerente", "Nessuna misconcezione dominante"}:
        return fallback
    return cleaned


def _is_specific_misconception_key(key: str | None) -> bool:
    return bool(key and key not in {"superficial_no_reasoning", "mixed_inconsistent"})


def _infer_universal_error_type(primary_misconception: dict[str, Any]) -> str:
    key = _normalize_misconception_key(primary_misconception.get("misconception"))
    if key in MISCONCEPTION_TO_ERROR_TYPE:
        return MISCONCEPTION_TO_ERROR_TYPE[key]

    normalized_context = _normalize_text(
        " ".join(
            [
                str(primary_misconception.get("label") or ""),
                str(primary_misconception.get("description") or ""),
                str(primary_misconception.get("misconception") or ""),
            ]
        )
    )
    if any(token in normalized_context for token in ["procedur", "sequenza", "passaggio", "ordine"]):
        return "procedural_error"
    if any(token in normalized_context for token in ["meccanic", "automat", "regola", "ripete"]):
        return "mechanical_application"
    if any(token in normalized_context for token in ["confond", "scambia", "confronta", "criterio"]):
        return "concept_confusion"
    if any(token in normalized_context for token in ["modello", "rappresentazione", "schema mentale", "intuizione"]):
        return "wrong_mental_model"
    return "incomplete_reasoning"


def _build_intervention_from_error_type(error_type: str, target_students: list[str], duration_minutes: int) -> dict[str, Any]:
    strategy = UNIVERSAL_INTERVENTION_PLAYBOOK.get(error_type) or UNIVERSAL_INTERVENTION_PLAYBOOK["incomplete_reasoning"]
    return {
        "title": strategy["title"],
        "error_type": UNIVERSAL_ERROR_TYPES.get(error_type, UNIVERSAL_ERROR_TYPES["incomplete_reasoning"]),
        "objective": strategy["objective"],
        "steps": strategy["steps"],
        "teacher_questions": strategy["teacher_questions"],
        "key_question": strategy["key_question"],
        "what_to_observe": strategy["what_to_observe"],
        "typical_error_to_correct": strategy["typical_error_to_correct"],
        "target_students": target_students,
        "duration_minutes": duration_minutes,
    }


_CONTENT_STOPWORDS = {
    "il",
    "lo",
    "la",
    "i",
    "gli",
    "le",
    "un",
    "una",
    "uno",
    "di",
    "da",
    "del",
    "della",
    "dei",
    "delle",
    "in",
    "con",
    "su",
    "per",
    "tra",
    "fra",
    "e",
    "o",
    "ma",
    "che",
    "non",
    "si",
    "nel",
    "nella",
    "nei",
    "nelle",
    "the",
    "and",
    "or",
    "to",
    "of",
    "for",
    "with",
    "is",
    "are",
    "this",
    "that",
}

_GENERIC_REASONING_TOKENS = {
    "errore",
    "concettuale",
    "ragionamento",
    "procedura",
    "confusione",
    "incompleto",
    "incerto",
    "risposta",
    "studenti",
    "quesito",
    "domanda",
}

_TOKEN_CANONICAL_MAP = {
    "sin": "seno",
    "seno": "seno",
    "cos": "coseno",
    "coseno": "coseno",
    "tan": "tangente",
    "tangente": "tangente",
    "opposto": "lato_opposto",
    "opposta": "lato_opposto",
    "adiacente": "lato_adiacente",
    "adiacenti": "lato_adiacente",
    "ipotenusa": "ipotenusa",
    "frazione": "frazione",
    "frazioni": "frazione",
    "equivalenti": "equivalenza",
    "equivalente": "equivalenza",
    "equivalenza": "equivalenza",
    "denominatore": "denominatore",
    "numeratore": "numeratore",
    "rapporto": "rapporto",
    "rapporti": "rapporto",
    "equazione": "equazione",
    "equazioni": "equazione",
    "radice": "radice",
    "potenza": "potenza",
    "angolo": "angolo",
    "angoli": "angolo",
}


def _canonical_content_token(token: str) -> str:
    token = re.sub(r"[^a-zA-Z0-9_àèéìòù]", "", token.lower())
    if not token or token in _CONTENT_STOPWORDS:
        return ""
    if token in _TOKEN_CANONICAL_MAP:
        return _TOKEN_CANONICAL_MAP[token]
    if len(token) <= 2:
        return ""
    return token


def _extract_content_tokens(text: str) -> set[str]:
    normalized = _normalize_text(text)
    parts = re.findall(r"[a-zA-Z0-9_àèéìòù]+", normalized)
    return {canon for canon in (_canonical_content_token(part) for part in parts) if canon and canon not in _GENERIC_REASONING_TOKENS}


def _build_content_summary_from_tokens(tokens: set[str]) -> str:
    if {"seno", "coseno", "lato_opposto", "lato_adiacente"}.issubset(tokens):
        return "Confusione tra seno e coseno e tra i lati associati all'angolo."
    if {"seno", "coseno"}.issubset(tokens):
        return "Gli studenti confondono seno e coseno nella scelta del rapporto corretto."
    if {"lato_opposto", "lato_adiacente"}.issubset(tokens):
        return "Gli studenti non distinguono con stabilita lato opposto e lato adiacente rispetto all'angolo di riferimento."
    if {"frazione", "equivalenza"}.issubset(tokens):
        return "Gli studenti confrontano o trasformano frazioni senza preservare il valore di equivalenza."
    if {"numeratore", "denominatore"}.issubset(tokens):
        return "Gli studenti confondono il ruolo di numeratore e denominatore nel significato della frazione."
    if {"equazione", "segno"}.issubset(tokens):
        return "Gli studenti alterano il significato dell'equazione durante i passaggi di trasformazione."
    top = sorted(tokens)[:3]
    if not top:
        return "Misconception di contenuto non ancora sufficientemente specificata."
    focus = ", ".join(top)
    return f"Gli studenti mostrano una misconcezione ricorrente su: {focus}."


def _derive_content_misconception(assessment: dict[str, Any], evaluations: list[dict[str, Any]], question_indexes: list[int]) -> dict[str, Any] | None:
    question_text_by_index = {question["index"]: question["text"] for question in assessment.get("questions", [])}
    relevant_indexes = set(question_indexes or question_text_by_index.keys())
    candidates = []
    for item in evaluations:
        if item.get("question_index") not in relevant_indexes:
            continue
        if item.get("correctness") == "correct":
            continue
        note = str(item.get("misconception_note") or "")
        combined = " ".join(
            [
                note,
                str(item.get("answer_text") or ""),
                str(question_text_by_index.get(item.get("question_index"), "")),
            ]
        )
        tokens = _extract_content_tokens(combined)
        if not tokens:
            continue
        candidates.append(
            {
                "tokens": tokens,
                "student": item.get("student_name"),
                "question_index": item.get("question_index"),
                "evidence": str(item.get("answer_text") or "").strip(),
            }
        )

    if not candidates:
        return None

    clusters: list[dict[str, Any]] = []
    for candidate in candidates:
        assigned = False
        for cluster in clusters:
            overlap = len(cluster["tokens"] & candidate["tokens"])
            if overlap >= 2 or (overlap >= 1 and len(candidate["tokens"]) <= 3):
                cluster["tokens"] |= candidate["tokens"]
                cluster["students"].add(candidate["student"])
                cluster["questions"].add(candidate["question_index"])
                if candidate["evidence"]:
                    cluster["evidence"].append(candidate["evidence"])
                assigned = True
                break
        if not assigned:
            clusters.append(
                {
                    "tokens": set(candidate["tokens"]),
                    "students": {candidate["student"]},
                    "questions": {candidate["question_index"]},
                    "evidence": [candidate["evidence"]] if candidate["evidence"] else [],
                }
            )

    best = sorted(
        clusters,
        key=lambda cluster: (
            -(len(cluster["students"]) * 3 + len(cluster["questions"]) * 2 + len(cluster["evidence"])),
            -len(cluster["tokens"]),
        ),
    )[0]

    summary = _build_content_summary_from_tokens(best["tokens"])
    related_questions = sorted(q for q in best["questions"] if q is not None)
    evidence = [quote for quote in best["evidence"] if quote][:2]
    question_index = related_questions[0] if related_questions else None
    question_text = question_text_by_index.get(question_index, "") if question_index is not None else ""
    ready_example = ""
    if question_text:
        ready_example = f"Q{question_index}: {question_text}"
        if evidence:
            ready_example = f"{ready_example} | Errore osservato: \"{evidence[0]}\""

    return {
        "summary": summary,
        "tokens": sorted(best["tokens"]),
        "related_questions": related_questions,
        "students": sorted(student for student in best["students"] if student),
        "evidence_quotes": evidence,
        "ready_example": ready_example,
    }


def _build_fast_exit_checks(assessment: dict[str, Any], related_questions: list[int], content_summary: str) -> list[str]:
    questions_by_index = {question["index"]: question["text"] for question in assessment.get("questions", [])}
    selected = [questions_by_index[q] for q in related_questions if q in questions_by_index][:2]
    checks = []
    for idx, text in enumerate(selected, start=1):
        checks.append(f"Check {idx}: In 30 secondi, indica il criterio corretto per questo item: {text}")
    while len(checks) < 2:
        checks.append(f"Check {len(checks) + 1}: Spiega in una frase quale errore evitare rispetto a: {content_summary}")
    return checks


def _content_board_text(question_text: str, content_summary: str, error_type: str) -> list[str]:
    return [
        f"Scrivi alla lavagna: {question_text}",
        f"Sottolinea il punto che crea la confusione: {content_summary}",
        f"Cerchia il passaggio che separa la risposta corretta da quella errata per {error_type}.",
    ]


def _content_student_say(question_text: str, content_summary: str, evidence_quotes: list[str], error_type: str) -> list[str]:
    answers = []
    if evidence_quotes:
        answers.extend([f'Risposta errata osservata: "{quote}"' for quote in evidence_quotes[:2]])
    if error_type == "Confusione tra concetti":
        answers.append("Probabile risposta: 'Ho scelto l'altro concetto perché mi sembrava uguale.'")
    elif error_type == "Applicazione meccanica":
        answers.append("Probabile risposta: 'Ho usato la regola di sempre perché prima funzionava.'")
    elif error_type == "Errore procedurale":
        answers.append("Probabile risposta: 'Ho fatto i passaggi nell'ordine che ricordavo.'")
    elif error_type == "Modello mentale errato":
        answers.append("Probabile risposta: 'Per me funziona così.'")
    else:
        answers.append(f"Probabile risposta: 'Non sono sicuro, ma mi sembra legato a {content_summary}.'")
    answers.append(f"La risposta corretta deve riferirsi direttamente al quesito: {question_text}")
    return answers


def _content_teacher_reaction(error_type: str, content_summary: str, question_text: str, evidence_quotes: list[str]) -> list[str]:
    reactions = [
        f"Scrivi alla lavagna: {question_text}",
        f"Chiedi: dove vi state confondendo rispetto a {content_summary}?",
    ]
    if evidence_quotes:
        reactions.append(f"Poi mostra: '{evidence_quotes[0]}' e chiedi perché sembra plausibile ma non regge.")
    reactions.extend(
        [
            "Chiedi agli studenti di dire ad alta voce quale dettaglio li ha portati alla risposta sbagliata.",
            "Poi mostra un secondo quesito della stessa verifica e chiedi se commetterebbero lo stesso errore.",
            f"Chiudi chiedendo: cosa fate per non ricadere in {content_summary}?",
        ]
    )
    return reactions


def _build_simulazione_in_aula(
    question_text: str,
    content_summary: str,
    error_type: str,
    evidence_quotes: list[str],
) -> dict[str, Any]:
    return {
        "teacher_action": [
            f"Scrivi alla lavagna: {question_text}",
            f"Indica il punto esatto che attiva {content_summary}.",
            "Mostra la correzione usando le stesse parole usate dagli studenti nell'errore.",
        ],
        "expected_student_mistakes": _content_student_say(question_text, content_summary, evidence_quotes, error_type)[:3],
        "correction_flow": [
            "1. Fai dire il ragionamento dello studente senza correggerlo subito.",
            "2. Rimettere a confronto la risposta sbagliata con il testo del quesito.",
            "3. Scrivi la regola corretta alla lavagna in linguaggio degli studenti.",
            "4. Verifica con un secondo quesito della stessa verifica che il criterio regga.",
        ],
    }


def _cognitive_insight(content_summary: str, error_type: str, question_text: str, evidence_quotes: list[str]) -> str:
    summary = _normalize_text(content_summary)
    if error_type == "Confusione tra concetti":
        if any(token in summary for token in ["seno", "coseno", "angolo", "lato_opposto", "lato_adiacente"]):
            return "Gli studenti si affidano alla somiglianza tra i termini e perdono il rapporto corretto con l'angolo e i lati di riferimento."
        return "Gli studenti confondono due concetti vicini e scelgono in base alla somiglianza superficiale, non al criterio che li distingue."
    if error_type == "Applicazione meccanica":
        return "Gli studenti applicano una regola memorizzata senza controllare se il quesito richiede davvero quella strategia."
    if error_type == "Errore procedurale":
        return "Gli studenti ricordano i passaggi solo in parte e perdono il controllo dell'ordine o del punto in cui verificare il risultato."
    if error_type == "Modello mentale errato":
        return "Gli studenti usano un modello iniziale che sembra coerente, ma non descrive bene il problema reale e va sostituito."
    return "Gli studenti saltano un passaggio intermedio e arrivano alla risposta senza una catena logica abbastanza solida."


def _consequence_if_not_intervened(content_summary: str, error_type: str) -> str:
    variants = _misconception_variants(content_summary)
    focus = variants[0] if variants else content_summary
    if error_type == "Confusione tra concetti":
        return f"Se non intervieni, continueranno a usare {focus} anche quando il criterio corretto cambia, e l'errore si ripeterà in esercizi nuovi."
    if error_type == "Applicazione meccanica":
        return f"Se non intervieni, applicheranno la stessa routine su ogni quesito e sbaglieranno appena il formato cambia."
    if error_type == "Errore procedurale":
        return f"Se non intervieni, continueranno a perdere il controllo dei passaggi e faranno errori a catena nelle verifiche successive."
    if error_type == "Modello mentale errato":
        return f"Se non intervieni, il modello sbagliato resterà stabile e condizionerà tutto il lavoro futuro su questo tema."
    return f"Se non intervieni, continueranno a rispondere per intuizione invece che per criterio, e l'errore si trascinerà nei prossimi compiti."


def _domani_in_classe_line(content_summary: str, variants: list[str]) -> str:
    focus = variants[0] if variants else content_summary
    return f"Domani in classe: scrivi un item reale, fai dire dov'è la confusione su {focus} e chiudi con un secondo esempio lampo."


def _misconception_variants(content_summary: str) -> list[str]:
    summary = _normalize_text(content_summary)
    variants = []
    if any(token in summary for token in ["seno", "coseno"]):
        variants.extend([
            "confusione tra seno e coseno",
            "scambio tra il rapporto giusto e quello sbagliato",
            "uso casuale dei rapporti trigonometrici",
        ])
    if any(token in summary for token in ["opposto", "adiacente"]):
        variants.extend([
            "scambio tra lato opposto e lato adiacente",
            "confusione tra i lati rispetto all'angolo",
            "lettura imprecisa del lato di riferimento",
        ])
    if any(token in summary for token in ["frazione", "equivalenza"]):
        variants.extend([
            "uso del numero senza rispettare la relazione",
            "lettura superficiale della frazione",
            "confronto errato del valore rappresentato",
        ])
    if any(token in summary for token in ["procedura", "passaggio", "ordine"]):
        variants.extend([
            "ordine dei passaggi non controllato",
            "sequenza applicata in modo automatico",
            "passaggio operativo saltato o invertito",
        ])
    if not variants:
        variants.extend([
            content_summary,
            "confusione sul criterio corretto",
            "uso del segnale sbagliato per decidere",
        ])
    return list(dict.fromkeys([variant for variant in variants if variant]))


def _build_topic_grounded_intervention(
    assessment: dict[str, Any],
    error_type: str,
    content_summary: str,
    ready_example: str,
    evidence_quotes: list[str],
    related_questions: list[int],
    target_students: list[str],
    duration_minutes: int,
    *,
    consolidation: bool = False,
) -> dict[str, Any]:
    base = UNIVERSAL_INTERVENTION_PLAYBOOK.get(error_type) or UNIVERSAL_INTERVENTION_PLAYBOOK["incomplete_reasoning"]
    error_label = UNIVERSAL_ERROR_TYPES.get(error_type, UNIVERSAL_ERROR_TYPES["incomplete_reasoning"])
    variants = _misconception_variants(content_summary)
    objective = f"Correggere la misconcezione: {content_summary}"
    if consolidation:
        objective = f"Consolidare il trasferimento dopo la correzione di: {content_summary}"
    title_prefix = "Consolidamento" if consolidation else "Intervento mirato"
    why_this_helps = f"Combina il pattern cognitivo ({error_label.lower()}) con il contenuto realmente emerso nelle risposte."
    steps = []
    for step in base["steps"]:
        steps.append(
            {
                "instruction": f"{step['instruction']} Focus disciplinare: {content_summary}",
                "prompt": step.get("prompt"),
            }
        )
    question_text = ready_example.split(" | Errore osservato:")[0]
    why_error_happens = _cognitive_insight(content_summary, error_label, question_text, evidence_quotes)
    teacher_questions = list(base["teacher_questions"]) + [
        f"Quale elemento del quesito vi fa scegliere tra: {variants[0] if variants else content_summary}?",
        "Quale confronto tra due casi simili mostra che ora il criterio e corretto?",
    ]
    classroom_script = _content_teacher_reaction(error_type, content_summary, question_text or content_summary, evidence_quotes)
    expected_student_say = _content_student_say(question_text or content_summary, content_summary, evidence_quotes, error_type)
    what_to_observe = list(base["what_to_observe"]) + [
        f"Gli studenti non ripetono la misconcezione specifica: {content_summary}",
    ]
    return {
        "title": f"{title_prefix}: {base['title']}",
        "error_type": error_label,
        "content_misconception_summary": content_summary,
        "objective": objective,
        "why_this_helps": why_this_helps,
        "perche_succede_questo_errore": why_error_happens,
        "varianti_misconception": variants[:3],
        "concrete_example": ready_example or question_text or content_summary,
        "board_text": _content_board_text(question_text or content_summary, content_summary, error_label),
        "expected_student_say": expected_student_say,
        "teacher_reaction_steps": classroom_script,
        "ready_to_use_example": ready_example or "Usa un item reale della verifica dove la misconcezione e emersa.",
        "steps": steps,
        "teacher_questions": teacher_questions,
        "key_question": base["key_question"],
        "what_to_observe": what_to_observe,
        "typical_error_to_correct": base["typical_error_to_correct"],
        "fast_exit_check": _build_fast_exit_checks(assessment, related_questions, content_summary),
        "simulazione_in_aula": _build_simulazione_in_aula(question_text or content_summary, content_summary, error_label, evidence_quotes),
        "target_students": target_students,
        "duration_minutes": duration_minutes,
    }


def _build_short_follow_up(
    assessment: dict[str, Any],
    error_type: str,
    content_summary: str,
    ready_example: str,
    evidence_quotes: list[str],
    related_questions: list[int],
    target_students: list[str],
) -> dict[str, Any]:
    questions_by_index = {question["index"]: question["text"] for question in assessment.get("questions", [])}
    one_question = questions_by_index.get(related_questions[0], ready_example or content_summary)
    error_label = UNIVERSAL_ERROR_TYPES.get(error_type, UNIVERSAL_ERROR_TYPES["incomplete_reasoning"])
    why_error_happens = _cognitive_insight(content_summary, error_label, one_question, evidence_quotes)
    variants = _misconception_variants(content_summary)
    return {
        "title": "Richiamo rapido",
        "is_short_follow_up": True,
        "objective": f"Verificare subito che la correzione di {content_summary} regga su un secondo item.",
        "perche_succede_questo_errore": why_error_happens,
        "varianti_misconception": variants[:2],
        "teacher_prompt": [
            "Dove vi state confondendo adesso?",
            f"Cosa vi ha fatto scegliere questa risposta su {one_question}?",
            f"Ripetete il criterio senza usare la formula: {variants[0] if variants else content_summary}.",
        ],
        "fast_exit_check": [
            f"Indica in una frase cosa NON devi fare più su: {content_summary}",
            "Segna con un dito il passaggio che ti ha fatto cambiare idea.",
        ],
        "domani_in_classe": _domani_in_classe_line(content_summary, variants),
        "target_students": target_students,
        "duration_minutes": 5,
    }


def _promote_content_misconception(primary_misconception: dict[str, Any], content_signal: dict[str, Any] | None) -> dict[str, Any]:
    if not content_signal:
        return primary_misconception
    summary = str(content_signal.get("summary") or "").strip()
    if not summary:
        return primary_misconception
    promoted = dict(primary_misconception)
    promoted["content_misconception_summary"] = summary
    promoted["content_tokens"] = content_signal.get("tokens", [])
    promoted["content_ready_example"] = content_signal.get("ready_example", "")
    promoted["content_related_questions"] = content_signal.get("related_questions", [])
    promoted["content_evidence_quotes"] = content_signal.get("evidence_quotes", [])
    promoted["label"] = summary
    promoted["description"] = summary
    promoted["content_primary"] = True
    if not promoted.get("misconception"):
        promoted["misconception"] = "content_specific"
    return promoted


def _priority_label_from_metrics(*, error_rate: float, conceptual_importance: int, affected_students: int, indirect_students: int, core_understanding: bool) -> str:
    if error_rate >= 0.5:
        return "ALTA"
    if core_understanding and error_rate > 0.4:
        return "ALTA"
    if error_rate >= 0.3:
        return "MEDIA"
    return "BASSA"


def _priority_score_from_metrics(*, error_rate: float, conceptual_importance: int, affected_students: int, indirect_students: int) -> int:
    return round((error_rate * 100) + (conceptual_importance * 10) + (affected_students * 4) + (indirect_students * 2))


def _map_students_to_misconception(
    assessment: dict[str, Any],
    evaluations: list[dict[str, Any]],
    student_profiles: list[dict[str, Any]],
    primary_misconception: dict[str, Any],
) -> list[str]:
    related_questions = set(primary_misconception.get("content_related_questions") or primary_misconception.get("questions") or [])
    if not related_questions:
        return [profile["student_name"] for profile in student_profiles if profile.get("group") in {"misconception", "confused"}]

    direct_students = {
        item["student_name"]
        for item in evaluations
        if item.get("question_index") in related_questions
        and _normalize_misconception_key(item.get("misconception_type")) == _normalize_misconception_key(primary_misconception.get("misconception"))
    }
    indirect_students = {
        profile["student_name"]
        for profile in student_profiles
        if profile.get("group") in {"misconception", "confused"}
        and any(item.get("question_index") in related_questions and item.get("correctness") != "correct" for item in evaluations if item.get("student_name") == profile.get("student_name"))
    }
    mapped = sorted({*direct_students, *indirect_students})
    if mapped:
        return mapped
    profile_names = [
        profile["student_name"]
        for profile in student_profiles
        if profile.get("student_name") and profile.get("group") in {"misconception", "confused"}
    ]
    if profile_names:
        return profile_names
    return []


def _finalize_primary_misconception(
    assessment: dict[str, Any],
    evaluations: list[dict[str, Any]],
    student_profiles: list[dict[str, Any]],
    primary_misconception: dict[str, Any],
) -> dict[str, Any]:
    finalized = dict(primary_misconception)
    mapped_students = _map_students_to_misconception(assessment, evaluations, student_profiles, finalized)
    if mapped_students:
        finalized["students"] = mapped_students

    related_questions = set(finalized.get("content_related_questions") or finalized.get("questions") or [])
    primary_key = _normalize_misconception_key(finalized.get("misconception"))
    if related_questions and primary_key:
        direct_students = {
            item["student_name"]
            for item in evaluations
            if item.get("question_index") in related_questions
            and _normalize_misconception_key(item.get("misconception_type")) == primary_key
        }
        indirect_students = {
            profile["student_name"]
            for profile in student_profiles
            if profile.get("group") in {"misconception", "confused"}
            and any(item.get("question_index") in related_questions and item.get("correctness") != "correct" for item in evaluations if item.get("student_name") == profile.get("student_name"))
        }
        total_related_students = {
            item.get("student_id")
            for item in evaluations
            if item.get("question_index") in related_questions and item.get("student_id")
        }
        total_related_count = max(len(total_related_students), len(assessment.get("students", [])) or 1)
        affected = sorted({*direct_students, *indirect_students} or set(mapped_students))
        error_rate = len(affected) / total_related_count if total_related_count else 0.0
        severity_weight = MISCONCEPTION_TAXONOMY.get(primary_key, {}).get("severity_weight", 2)
        foundational = bool(finalized.get("content_primary")) or bool(finalized.get("content_misconception_summary")) or len(related_questions) >= 2 or severity_weight >= 3
        priority = _priority_label_from_metrics(
            error_rate=error_rate,
            conceptual_importance=severity_weight,
            affected_students=len(direct_students),
            indirect_students=len(indirect_students),
            core_understanding=foundational,
        )
        finalized["priority"] = priority
        if foundational and error_rate > 0.4:
            finalized["priority"] = "ALTA"
        finalized["priority_score"] = _priority_score_from_metrics(
            error_rate=error_rate,
            conceptual_importance=severity_weight,
            affected_students=len(direct_students),
            indirect_students=len(indirect_students),
        )
        finalized["error_rate"] = round(error_rate, 2)
        finalized["direct_student_count"] = len(direct_students)
        finalized["indirect_student_count"] = len(indirect_students)
        finalized["affected_students"] = affected
    elif finalized.get("students"):
        finalized["affected_students"] = finalized["students"]
    return finalized


def _dominant_question_misconception(subset: list[dict[str, Any]]) -> str | None:
    counts = Counter(
        key
        for key in (_normalize_misconception_key(item.get("misconception_type")) for item in subset)
        if _is_specific_misconception_key(key)
    )
    if not counts:
        return None
    key, count = counts.most_common(1)[0]
    correct_count = sum(1 for item in subset if item.get("correctness") == "correct")
    if count < 2 or count <= correct_count:
        return None
    if list(counts.values()).count(count) > 1:
        return None
    return key


def _primary_misconception_from_questions(
    question_support: dict[str, list[dict[str, Any]]],
    question_dominant: dict[int, str],
) -> dict[str, Any] | None:
    candidates = []
    for key, supports in question_support.items():
        related_questions = sorted({support["question_index"] for support in supports})
        student_ids = sorted({sid for support in supports for sid in support["student_ids"] if sid})
        student_count = len(student_ids)
        question_count = len(related_questions)
        if question_count < 2 or student_count < 3:
            continue
        if not all(question_dominant.get(q) == key for q in related_questions):
            continue
        severity_weight = MISCONCEPTION_TAXONOMY[key]["severity_weight"]
        candidates.append(
            {
                "id": key,
                "misconception": key,
                "label": _taxonomy_label(key),
                "description": MISCONCEPTION_TAXONOMY[key]["description"],
                "students": sorted({student for support in supports for student in support["students"]}),
                "questions": related_questions,
                "severity": "high" if question_count >= 2 and student_count >= 3 else "medium",
                "frequency": student_count,
                "question_count": question_count,
                "evidence_quotes": [quote for support in supports for quote in support.get("evidence_quotes", [])][:3],
                "importance_score": (question_count * 100) + (student_count * 10) + severity_weight,
                "secondary": [],
                "is_dominant": True,
            }
        )
    if not candidates:
        return None
    return sorted(candidates, key=lambda item: (-item["question_count"], -item["frequency"], -item["importance_score"], item["label"]))[0]


def _answer_points(reasoning_type: str) -> float:
    return {
        "correct reasoning": 1.0,
        "superficial": 0.78,
        "confused / incomplete": 0.42,
        "guessing": 0.25,
        "misconception": 0.2,
    }.get(reasoning_type, 0.35)


def _openai_client() -> OpenAI | None:
    if not settings.OPENAI_API_KEY:
        return None
    return OpenAI(api_key=settings.OPENAI_API_KEY)


def _call_reasoning_agent(system_text: str, payload: dict[str, Any], schema_name: str, schema: dict[str, Any]) -> dict[str, Any] | None:
    client = _openai_client()
    if client is None:
        return None
    response = client.responses.create(
        model=AGENT_MODEL,
        temperature=0,
        max_output_tokens=600,
        input=[
            {
                "role": "system",
                "content": [{"type": "input_text", "text": system_text}],
            },
            {
                "role": "user",
                "content": [{"type": "input_text", "text": json.dumps(payload, ensure_ascii=False)}],
            },
        ],
        text={
            "format": {
                "type": "json_schema",
                "name": schema_name,
                "strict": True,
                "schema": schema,
            }
        },
    )
    return json.loads(response.output_text or "{}")


def _normalize_text(value: str | None) -> str:
    if not value:
        return ""
    return re.sub(r"\s+", " ", str(value).lower()).strip()


def _contains_any(text: str, phrases: list[str]) -> bool:
    return any(phrase in text for phrase in phrases)


def _count_sentence_cues(text: str) -> int:
    cues = ["perché", "perche", "because", "since", "quindi", "dunque", "therefore", "spiega", "più", "piu", "uguale", "equival", "confront", "divide", "semplific", "common"]
    return sum(1 for cue in cues if cue in text)


def _semantic_misconception_key(text: str, question_index: int, answer_text: str = "") -> str | None:
    text = _normalize_text(text)
    combined = f"{text} {_normalize_text(answer_text)}"
    if not combined.strip():
        return None
    if question_index in {2, 3, 5} and _contains_any(combined, ["numero sopra", "numero sotto", "sopra e sotto", "2 e 4", "3 e 4", "4 e 8", "pari", "dopp", "più grande", "piu grande", "più piccolo", "piu piccolo"]):
        return "compare_absolute_numbers"
    if _contains_any(combined, ["procedura", "procedur", "calcolo", "somma", "addizione", "dividere", "moltiplicare", "regola"]):
        return "incorrect_procedural"
    if _contains_any(combined, ["parte di un intero", "parti uguali", "tutto", "intero diviso", "frazione e denominatore", "numero sopra e uno sotto"]):
        return "weak_fraction_definition"
    if _contains_any(combined, ["disegna", "colora", "rappresent", "modello", "linea dei numeri", "area", "cerchio", "rettangolo"]):
        return "cannot_visualize_fraction"
    if _contains_any(combined, ["mi sembra", "non so", "forse", "boh", "a occhio", "penso", "credo"]):
        return "confused_low_confidence"
    if _contains_any(combined, ["sì", "no", "uguale", "metà", "pari", "doppio"]) and not _contains_any(combined, ["perché", "spiega", "semplific", "stesso valore", "ragion"]):
        return "superficial_no_reasoning"
    return None


def _fallback_answer_evaluation(question: dict[str, Any], answer_text: str, student_name: str) -> dict[str, Any]:
    normalized = _normalize_text(answer_text)
    correctness = "unclear"
    reasoning_type = "confused / incomplete"
    misconception_type = None
    confidence = 0.5
    if not normalized:
        return {
            "student_name": student_name,
            "question_index": question["index"],
            "question_text": question["text"],
            "answer_text": answer_text,
            "correctness": "unclear",
            "reasoning_type": "guessing",
            "misconception_type": None,
            "misconception_note": None,
            "confidence": 0.12,
        }

    if _contains_any(normalized, ["non so", "non sono sicuro", "forse", "?", "mi sembra", "boh"]):
        reasoning_type = "guessing"
        correctness = "unclear"
        misconception_type = _semantic_misconception_key(answer_text, question["index"])
        confidence = 0.35
    else:
        misconception_type = _semantic_misconception_key(answer_text, question["index"])
        if question["index"] == 1:
            if _contains_any(normalized, ["parte di un intero", "parti uguali", "tutto", "intero diviso"]):
                correctness = "correct"
                reasoning_type = "correct reasoning"
                confidence = 0.95
            elif _contains_any(normalized, ["numero sopra e uno sotto", "numero sopra e sotto", "numeratore", "denominatore"]):
                correctness = "incorrect"
                reasoning_type = "misconception"
                misconception_type = misconception_type or "weak_fraction_definition"
                confidence = 0.78
            elif len(normalized.split()) <= 5:
                correctness = "unclear"
                reasoning_type = "superficial"
                confidence = 0.45
            else:
                correctness = "unclear"
                reasoning_type = "confused / incomplete"
                confidence = 0.5
        elif question["index"] == 2:
            if _contains_any(normalized, ["stesso valore", "equivalenti", "uguale", "semplific", "1/2", "metà", "moltiplic", "divid"]):
                correctness = "correct"
                reasoning_type = "correct reasoning"
                confidence = 0.96
            elif misconception_type:
                correctness = "incorrect"
                reasoning_type = "misconception"
                confidence = 0.84
            elif _contains_any(normalized, ["sì", "no", "uguali"]) and len(normalized.split()) <= 5:
                correctness = "unclear"
                reasoning_type = "superficial"
                confidence = 0.5
            else:
                correctness = "unclear"
                reasoning_type = "confused / incomplete"
                confidence = 0.55
        elif question["index"] == 3:
            if _contains_any(normalized, ["denominatore comune", "9/12", "8/12", "cross", "confront", "quarti", "terzi", "stesso denominatore"]):
                correctness = "correct"
                reasoning_type = "correct reasoning"
                confidence = 0.97
            elif misconception_type:
                correctness = "incorrect"
                reasoning_type = "misconception"
                confidence = 0.9
            elif _contains_any(normalized, ["non sono sicuro", "non so", "?", "forse"]):
                correctness = "unclear"
                reasoning_type = "guessing"
                confidence = 0.33
            else:
                correctness = "unclear"
                reasoning_type = "confused / incomplete"
                confidence = 0.58
        elif question["index"] == 4:
            if _contains_any(normalized, ["parti uguali", "coloro 2", "2 parti su 5", "diviso in 5", "disegno un intero"]):
                correctness = "correct"
                reasoning_type = "correct reasoning"
                confidence = 0.94
            elif len(normalized.split()) <= 4 and _contains_any(normalized, ["2/5", "2 e 5", "2 sopra 5"]):
                correctness = "unclear"
                reasoning_type = "superficial"
                confidence = 0.48
            else:
                correctness = "unclear"
                reasoning_type = "confused / incomplete"
                confidence = 0.56
        else:
            if _contains_any(normalized, ["4/8", "1/2", "metà", "uguale", "divido per 2", "diviso per 4"]):
                correctness = "correct"
                reasoning_type = "correct reasoning"
                confidence = 0.97
            elif misconception_type:
                correctness = "incorrect"
                reasoning_type = "misconception"
                confidence = 0.85
            else:
                correctness = "unclear"
                reasoning_type = "confused / incomplete"
                confidence = 0.52

        if correctness == "correct" and reasoning_type != "correct reasoning":
            reasoning_type = "superficial"
        if reasoning_type == "superficial":
            confidence = 0.62

    confidence = max(0.0, min(1.0, round(confidence, 2)))
    return {
        "student_name": student_name,
        "question_index": question["index"],
        "question_text": question["text"],
        "answer_text": answer_text,
        "correctness": correctness,
        "reasoning_type": reasoning_type,
        "misconception_type": misconception_type,
        "misconception_note": None,
        "confidence": confidence,
    }


def evaluate_answer(question: dict[str, Any], answer_text: str, student_name: str) -> dict[str, Any]:
    prompt = {
        "question": {
            "index": question["index"],
            "text": question["text"],
            "expected_skill": question.get("expected_skill", ""),
        },
        "answer_text": answer_text,
        "student_name": student_name,
        "instructions": [
            "Judge the student's reasoning semantically, not by keywords alone.",
            "Return correctness as correct, incorrect, or unclear.",
            "Return reasoning_type as correct reasoning, superficial, misconception, confused / incomplete, or guessing.",
            "If a misconception exists, use a short conceptual description such as 'compares absolute numbers instead of ratio'.",
            "Prefer the main reasoning pattern over minor wording details.",
        ],
    }
    llm_result = _call_reasoning_agent(
        "You are EvaluatorAgent. Analyse how the student is reasoning and return only the requested JSON.",
        prompt,
        "answer_evaluation",
        ANSWER_EVALUATION_SCHEMA,
    )
    if llm_result is not None:
        llm_misconception = llm_result.get("misconception_type")
        misconception_key = _normalize_misconception_key(llm_misconception) or _semantic_misconception_key(answer_text, question["index"], llm_misconception)
        return {
            "student_name": student_name,
            "question_index": question["index"],
            "question_text": question["text"],
            "answer_text": answer_text,
            "correctness": llm_result["correctness"],
            "reasoning_type": llm_result["reasoning_type"],
            "misconception_type": misconception_key,
            "misconception_note": llm_misconception,
            "confidence": round(float(llm_result["confidence"]), 2),
        }
    return _fallback_answer_evaluation(question, answer_text, student_name)


def _ingest_documents_background(run_id: UUID, file_paths: list[str]) -> None:
    close_old_connections()
    try:
        run = AnalysisRun.objects.get(pk=run_id)
        run.status = AnalysisRun.Status.RUNNING
        run.current_agent = "DocumentIngestionAgent"
        run.progress = 5
        run.save(update_fields=["status", "current_agent", "progress", "updated_at"])
        time.sleep(0.3)

        submissions = []
        total = len(file_paths)
        for index, file_path in enumerate(file_paths, start=1):
            extracted = extract_student_submission_from_pdf(
                Path(file_path),
                student_label=f"Studente {index}",
                fallback_to_fixture=settings.DEMO_FALLBACK_TO_FIXTURE,
            )
            submissions.append(extracted)
            _append_trace(run, "DocumentIngestionAgent", "completed", extracted["summary"])
            run.progress = 5 + int((index / total) * 15)
            run.save(update_fields=["progress", "trace", "updated_at"])
            time.sleep(0.2)

        run.document = {
            "page_count": len(file_paths),
            "document_pages": [],
            "raw_extraction": {
                "source": "batch-upload",
                "source_files": [Path(fp).name for fp in file_paths],
                "submissions": [
                    {
                        "student_display_name": item["document"]["raw_extraction"].get("student_display_name"),
                        "source": item["document"]["raw_extraction"].get("source"),
                        "openai_error": item["document"]["raw_extraction"].get("openai_error"),
                    }
                    for item in submissions
                ],
            },
            "extraction_confidence": round(sum(item["document"]["extraction_confidence"] for item in submissions) / max(len(submissions), 1), 2),
            "needs_review": any(item["document"]["needs_review"] for item in submissions),
        }
        run.assessment = _merge_submissions(submissions)
        run.status = AnalysisRun.Status.REVIEW_REQUIRED if run.document["needs_review"] else AnalysisRun.Status.READY
        run.progress = 20
        run.save()
    except Exception as exc:  # noqa: BLE001
        try:
            run = AnalysisRun.objects.get(pk=run_id)
            run.status = AnalysisRun.Status.FAILED
            run.errors = list(run.errors or []) + [str(exc), traceback.format_exc()]
            _append_trace(run, "DocumentIngestionAgent", "failed", str(exc))
            run.save(update_fields=["status", "errors", "trace", "updated_at"])
        except Exception:
            pass
    finally:
        close_old_connections()
        import shutil
        tmpdir = file_paths[0].rsplit("/", 1)[0] if file_paths else None
        if tmpdir:
            shutil.rmtree(tmpdir, ignore_errors=True)


def create_run_from_uploads(*, subject: str, class_name: str, learning_objective: str, uploaded_files: list[Any]) -> AnalysisRun:
    filenames = [file.name for file in uploaded_files]
    run = _create_run(
        subject,
        class_name,
        learning_objective,
        pdf_filename=", ".join(filenames),
        source_files=filenames,
    )
    import tempfile
    file_paths = []
    tmpdir = tempfile.mkdtemp()
    for index, uploaded_file in enumerate(uploaded_files, start=1):
        safe_name = f"student_{index}_{uploaded_file.name}"
        tmp_path = Path(tmpdir) / safe_name
        with open(tmp_path, "wb") as f:
            for chunk in uploaded_file.chunks():
                f.write(chunk)
        file_paths.append(str(tmp_path))
    thread = threading.Thread(target=_ingest_documents_background, args=(run.id, file_paths), daemon=True)
    thread.start()
    return run


def _sample_run_background(run_id: UUID, sample_files: list[tuple[str, bytes]]) -> None:
    close_old_connections()
    import shutil
    import tempfile
    tmpdir = tempfile.mkdtemp()
    try:
        run = AnalysisRun.objects.get(pk=run_id)
        run.status = AnalysisRun.Status.RUNNING
        run.current_agent = "DocumentIngestionAgent"
        run.progress = 5
        run.save(update_fields=["status", "current_agent", "progress", "updated_at"])
        time.sleep(0.3)

        file_paths = []
        for student_name, pdf_bytes in sample_files:
            safe_name = f"{student_name.lower().replace(' ', '_')}.pdf"
            tmp_path = Path(tmpdir) / safe_name
            with open(tmp_path, "wb") as f:
                f.write(pdf_bytes)
            file_paths.append((student_name, str(tmp_path)))

        submissions = []
        total = len(file_paths)
        for index, (student_name, file_path) in enumerate(file_paths, start=1):
            extracted = extract_student_submission_from_pdf(
                Path(file_path),
                student_label=student_name,
                fallback_to_fixture=True,
            )
            submissions.append(extracted)
            _append_trace(run, "DocumentIngestionAgent", "completed", extracted["summary"])
            run.progress = 5 + int((index / total) * 15)
            run.save(update_fields=["progress", "trace", "updated_at"])
            time.sleep(0.2)

        run.document = {
            "page_count": len(submissions),
            "document_pages": [],
            "raw_extraction": {
                "source": "sample-batch",
                "source_files": [item["document"]["raw_extraction"]["student_display_name"] for item in submissions],
                "submissions": [
                    {
                        "student_display_name": item["document"]["raw_extraction"].get("student_display_name"),
                        "source": item["document"]["raw_extraction"].get("source"),
                        "openai_error": item["document"]["raw_extraction"].get("openai_error"),
                    }
                    for item in submissions
                ],
            },
            "extraction_confidence": round(sum(item["document"]["extraction_confidence"] for item in submissions) / len(submissions), 2),
            "needs_review": any(item["document"]["needs_review"] for item in submissions),
        }
        run.assessment = _merge_submissions(submissions)
        run.status = AnalysisRun.Status.REVIEW_REQUIRED if run.document["needs_review"] else AnalysisRun.Status.READY
        run.progress = 20
        run.save()
    except Exception as exc:  # noqa: BLE001
        try:
            run = AnalysisRun.objects.get(pk=run_id)
            run.status = AnalysisRun.Status.FAILED
            run.errors = list(run.errors or []) + [str(exc), traceback.format_exc()]
            _append_trace(run, "DocumentIngestionAgent", "failed", str(exc))
            run.save(update_fields=["status", "errors", "trace", "updated_at"])
        except Exception:
            pass
    finally:
        close_old_connections()
        shutil.rmtree(tmpdir, ignore_errors=True)


def create_sample_run() -> AnalysisRun:
    students = [item["display_name"] for item in fixture_assessment()["students"]]
    sample_files = [(name, generate_sample_pdf_bytes_for_student(name)) for name in students]
    run = _create_run(
        "Matematica", "1A", "Comprendere le frazioni equivalenti",
        pdf_filename="sample_batch",
        source_files=[f"{name}.pdf" for name in students],
    )
    thread = threading.Thread(target=_sample_run_background, args=(run.id, sample_files), daemon=True)
    thread.start()
    return run


def create_run_from_fixture() -> AnalysisRun:
    run = _create_run(
        "Matematica",
        "1A",
        "Comprendere le frazioni equivalenti",
        pdf_filename="fixture_assessment.json",
        source_files=["fixture_assessment.json"],
    )
    run.document = {
        "page_count": 1,
        "document_pages": ["fixture"],
        "raw_extraction": {"source": "fixture"},
        "extraction_confidence": 0.98,
        "needs_review": False,
    }
    run.assessment = fixture_assessment()
    run.status = AnalysisRun.Status.READY
    run.progress = 18
    _append_trace(run, "DocumentIngestionAgent", "completed", "Fixture loaded successfully.")
    run.save()
    return run



def _run_background_pipeline(run_id: UUID) -> None:
    close_old_connections()
    try:
        run = AnalysisRun.objects.get(pk=run_id)
        if run.status not in {AnalysisRun.Status.READY, AnalysisRun.Status.REVIEW_REQUIRED}:
            return
        state = fixture_assessment() if not run.assessment else run.assessment
        run.status = AnalysisRun.Status.RUNNING
        run.current_agent = "AssessmentParserAgent"
        run.progress = 20
        run.save(update_fields=["status", "current_agent", "progress", "updated_at"])
        time.sleep(0.6)

        orchestrated = run_complete_analysis(run, state)
        orchestrated.save()
    except Exception as exc:  # noqa: BLE001
        try:
            run = AnalysisRun.objects.get(pk=run_id)
            run.status = AnalysisRun.Status.FAILED
            run.current_agent = "ReviewerAgent"
            run.errors = list(run.errors or []) + [str(exc), traceback.format_exc()]
            _append_trace(run, "ReviewerAgent", "failed", str(exc))
            run.save(update_fields=["status", "current_agent", "errors", "trace", "updated_at"])
        except Exception:
            pass
    finally:
        close_old_connections()


def start_analysis(run_id: UUID) -> AnalysisRun:
    run = AnalysisRun.objects.get(pk=run_id)
    if run.status == AnalysisRun.Status.RUNNING:
        return run
    thread = threading.Thread(target=_run_background_pipeline, args=(run_id,), daemon=True)
    thread.start()
    return run


def run_complete_analysis(run: AnalysisRun, assessment: dict[str, Any]) -> AnalysisRun:
    run.assessment = assessment
    evaluations: list[dict[str, Any]] = []
    student_evaluations: dict[str, list[dict[str, Any]]] = {student["id"]: [] for student in assessment["students"]}
    student_profiles: list[dict[str, Any]] = []

    answer_by_student = {student["id"]: {} for student in assessment["students"]}
    for answer in assessment["answer_matrix"]:
        answer_by_student[answer["student_id"]][answer["question_id"]] = answer["answer_text"]

    _simulate_progress(run, "AssessmentParserAgent", AnalysisRun.Status.RUNNING, 30, "Schema normalizzata e matrice risposte ricostruita.")
    time.sleep(0.4)

    for student in assessment["students"]:
        for question in assessment["questions"]:
            answer_text = answer_by_student[student["id"]].get(question["id"], "")
            evaluation = evaluate_answer(question, answer_text, student["display_name"])
            evaluation["student_id"] = student["id"]
            evaluations.append(evaluation)
            student_evaluations[student["id"]].append(evaluation)
        profile = _student_profile(student_evaluations[student["id"]])
        total_answers = len(student_evaluations[student["id"]]) or 1
        score = profile["score"]
        student_profiles.append(
            {
                "student_id": student["id"],
                "student_name": student["display_name"],
                "understanding_score": score,
                "group": profile["group"],
                "reasoning_profile": profile["group"],
                "summary": profile["summary"],
                "main_misconception": profile["dominant_misconception"],
                "confidence": profile["confidence"],
                "reasoning_counts": profile["reasoning_counts"],
                "reasoning_profile_it": {
                    "strong": "Comprensione solida",
                    "superficial": "Comprensione superficiale",
                    "misconception": "Errore concettuale",
                    "confused": "Comprensione incerta",
                }.get(profile["group"], profile["group"]),
            }
        )

    question_summaries = summarize_questions(assessment, evaluations)
    _simulate_progress(run, "AnswerEvaluationAgent", AnalysisRun.Status.RUNNING, 48, "Valutazioni semantiche generate per ogni risposta.")
    time.sleep(0.4)

    misconception_clusters, evidence_map, severity_estimates, primary_misconception, hidden_patterns = detect_misconceptions(assessment, evaluations, student_profiles)
    _simulate_progress(run, "MisconceptionDetectorAgent", AnalysisRun.Status.RUNNING, 64, "Cluster di misconcezioni individuati e ordinati per priorità.")
    time.sleep(0.4)

    student_clusters = cluster_students(assessment, student_profiles)
    _simulate_progress(run, "StudentClusteringAgent", AnalysisRun.Status.RUNNING, 78, "Studenti raggruppati per profilo di ragionamento.")
    time.sleep(0.4)

    action_plan, suggested_reteaching_strategy = plan_teacher_actions(assessment, primary_misconception, misconception_clusters, student_clusters)
    if suggested_reteaching_strategy.get("error_type"):
        primary_misconception["error_type"] = suggested_reteaching_strategy["error_type"]
    _simulate_progress(run, "TeacherActionAgent", AnalysisRun.Status.RUNNING, 90, "Piano didattico centrato sulla misconcezione principale preparato.")
    time.sleep(0.4)

    recovery_activity = generate_recovery_activity(assessment, misconception_clusters, student_clusters, primary_misconception)
    _simulate_progress(run, "RecoveryGeneratorAgent", AnalysisRun.Status.RUNNING, 96, "Attività di recupero differenziata pronta.")
    time.sleep(0.3)

    class_snapshot = _build_class_snapshot(student_profiles)
    
    is_consistent, consistency_issues = run_consistency_check(primary_misconception, action_plan, class_snapshot, question_summaries)
    if not is_consistent:
        _append_trace(run, "ReviewerAgent", "warning", f"Incoerenze rilevate: {consistency_issues}")
    
    _simulate_progress(run, "ReviewerAgent", AnalysisRun.Status.RUNNING, 98, "Sintesi finale e report in preparazione.")
    final_report = build_markdown_report(
        run,
        assessment,
        class_snapshot,
        student_profiles,
        question_summaries,
        misconception_clusters,
        primary_misconception,
        primary_misconception.get("secondary", []),
        hidden_patterns,
        evidence_map,
        severity_estimates,
        student_clusters,
        action_plan,
        suggested_reteaching_strategy,
        recovery_activity,
    )
    review_notes = [
        f"Errore concettuale principale: {_clean_label(primary_misconception.get('label'), 'Nessuna misconcezione dominante')}.",
        "Le raccomandazioni partono dal ragionamento osservato, non solo dalla correttezza.",
        "I gruppi studenti distinguono comprensione solida, superficiale, errore concettuale e comprensione incerta.",
    ]

    class_understanding = compute_class_understanding_score(evaluations, student_profiles)

    run.analysis = {
        "answer_evaluations": evaluations,
        "question_summaries": question_summaries,
        "student_understanding_scores": student_profiles,
        "class_snapshot": class_snapshot,
        "misconception_clusters": misconception_clusters,
        "primary_misconception": primary_misconception,
        "secondary_misconceptions": primary_misconception.get("secondary", []),
        "low_frequency_patterns_hidden": hidden_patterns,
        "evidence_map": evidence_map,
        "severity_estimates": severity_estimates,
        "student_groups": student_clusters,
        "student_clusters": student_clusters,
        "teacher_action_plan": action_plan,
        "suggested_reteaching_strategy": suggested_reteaching_strategy,
        "recovery_activity": recovery_activity,
        "class_understanding_score": class_understanding["class_understanding_score"],
        "class_understanding_label": class_understanding["class_understanding_label"],
        "accuracy_score": class_understanding["accuracy_score"],
        "reasoning_quality_score": class_understanding["reasoning_quality_score"],
        "stability_score": class_understanding["stability_score"],
    }
    run.review = {"review_notes": review_notes, "final_report": final_report}
    run.status = AnalysisRun.Status.COMPLETED
    run.current_agent = "ReviewerAgent"
    run.progress = 100
    _append_trace(run, "ReviewerAgent", "completed", "Sintesi finale rivista e resa coerente.")
    run.save()
    return run


def summarize_questions(assessment: dict[str, Any], evaluations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    summaries = []
    for question in assessment["questions"]:
        subset = [item for item in evaluations if item["question_index"] == question["index"]]
        total = len(subset) or 1
        correct = sum(1 for item in subset if item["correctness"] == "correct")
        incorrect = sum(1 for item in subset if item["correctness"] == "incorrect")
        unclear = sum(1 for item in subset if item["correctness"] == "unclear")
        reasoning_counts = Counter(item["reasoning_type"] for item in subset)
        dominant_misconception = _dominant_question_misconception(subset)
        dominant_reasoning = reasoning_counts.most_common(1)[0][0] if reasoning_counts else "confused / incomplete"
        misconception_counts = Counter(
            item["misconception_type"]
            for item in subset
            if _is_specific_misconception_key(item["misconception_type"])
        )
        summaries.append(
            {
                "question_id": question["id"],
                "question_index": question["index"],
                "question_text": question["text"],
                "correct_rate": round((correct / total) * 100),
                "incorrect_rate": round((incorrect / total) * 100),
                "unclear_rate": round((unclear / total) * 100),
                "reasoning_breakdown": {ANSWER_REASONING_LABELS.get(key, key): value for key, value in reasoning_counts.items()},
                "dominant_reasoning_type": ANSWER_REASONING_LABELS.get(dominant_reasoning, dominant_reasoning),
                "dominant_misconception": _taxonomy_label(dominant_misconception),
                "common_error_types": _misconception_labels_it([dominant_misconception]) if dominant_misconception else [],
                "confidence": round(sum(item["confidence"] for item in subset) / total, 2),
                "diagnostic_note": question_diagnostic(question["index"], subset, dominant_misconception),
            }
        )
    return summaries


def question_diagnostic(index: int, subset: list[dict[str, Any]], dominant_misconception: str | None) -> str:
    if dominant_misconception:
        label = _clean_label(_taxonomy_label(dominant_misconception), "errore concettuale")
        if label.lower() == "errore concettuale":
            return "La domanda evidenzia un errore concettuale."
        return f"La domanda evidenzia: {label.lower()}."
    if index == 2:
        return "L'equivalenza è compresa dagli studenti più forti, ma serve una giustificazione concettuale più esplicita."
    if index == 3:
        return "Il confronto tra frazioni resta fragile quando manca una strategia comune di confronto."
    if index == 5:
        return "Il contesto concreto facilita il richiamo, ma non basta senza spiegare il legame tra le rappresentazioni."
    return "La domanda discrimina bene tra comprensione corretta, spiegazione superficiale e ragionamento incompleto."


def detect_misconceptions(
    assessment: dict[str, Any],
    evaluations: list[dict[str, Any]],
    student_profiles: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], dict[str, Any], list[dict[str, Any]]]:
    clusters = []
    evidence_map = []
    severity_estimates = []
    hidden_patterns = []
    dominant_signals: dict[str, list[dict[str, Any]]] = defaultdict(list)
    evals_by_student: dict[str, list[dict[str, Any]]] = defaultdict(list)
    evals_by_question: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for eval_ in evaluations:
        if eval_.get("student_id"):
            evals_by_student[eval_["student_id"]].append(eval_)
        evals_by_question[eval_["question_index"]].append(eval_)

    question_dominant: dict[int, str] = {}
    question_support: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for question_index, items in evals_by_question.items():
        key_counts = Counter(
            key
            for key in (_normalize_misconception_key(item.get("misconception_type")) for item in items)
            if _is_specific_misconception_key(key)
        )
        if not key_counts:
            continue
        key = _dominant_question_misconception(items)
        if not key:
            continue
        question_dominant[question_index] = key
        question_support[key].append(
            {
                "question_index": question_index,
                "student_ids": sorted({item.get("student_id") for item in items if item.get("student_id") and _normalize_misconception_key(item.get("misconception_type")) == key}),
                "students": sorted({item["student_name"] for item in items if _normalize_misconception_key(item.get("misconception_type")) == key}),
                "count": key_counts[key],
            }
        )

    candidate_map: dict[str, dict[str, Any]] = {}
    for key, supports in question_support.items():
        related_questions = sorted({support["question_index"] for support in supports})
        direct_ids = {sid for support in supports for sid in support["student_ids"] if sid}
        indirect_ids = {
            item.get("student_id")
            for q in related_questions
            for item in evals_by_question.get(q, [])
            if item.get("student_id")
            and item.get("student_id") not in direct_ids
            and item.get("correctness") in {"incorrect", "unclear"}
        }
        indirect_ids = {sid for sid in indirect_ids if sid}
        affected_ids = sorted({*direct_ids, *indirect_ids})
        affected = sorted({student for support in supports for student in support["students"]} | {
            item["student_name"]
            for q in related_questions
            for item in evals_by_question.get(q, [])
            if item.get("student_name") and item.get("correctness") in {"incorrect", "unclear"}
        })
        student_count = len(affected_ids)
        indirect_count = len(indirect_ids)
        question_count = len(related_questions)
        evidence_quotes = [
            eval_["answer_text"]
            for student_id in affected_ids
            for eval_ in evals_by_student.get(student_id, [])
            if _normalize_misconception_key(eval_.get("misconception_type")) == key
        ][:3]
        semantically_consistent = question_count >= 2 and all(question_dominant.get(q) == key for q in related_questions)
        is_dominant = semantically_consistent and student_count >= 3
        if not is_dominant and student_count < 1:
            hidden_patterns.append(
                {
                    "misconception": _taxonomy_label(key),
                    "description": MISCONCEPTION_TAXONOMY[key]["description"],
                    "frequency": student_count,
                    "hidden": True,
                }
            )
            continue
        total_related_students = {
            item.get("student_id")
            for q in related_questions
            for item in evals_by_question.get(q, [])
            if item.get("student_id")
        }
        total_related_count = max(len(total_related_students), len(assessment.get("students", [])) or 1)
        error_rate = len(affected_ids) / total_related_count
        conceptual_importance = MISCONCEPTION_TAXONOMY[key]["severity_weight"]
        priority = _priority_label_from_metrics(
            error_rate=error_rate,
            conceptual_importance=conceptual_importance,
            affected_students=len(affected_ids),
            indirect_students=indirect_count,
            core_understanding=question_count >= 2 or conceptual_importance >= 3,
        )
        priority_score = _priority_score_from_metrics(
            error_rate=error_rate,
            conceptual_importance=conceptual_importance,
            affected_students=len(affected_ids),
            indirect_students=indirect_count,
        )
        importance_score = (student_count * MISCONCEPTION_TAXONOMY[key]["severity_weight"]) + (question_count * 2) + indirect_count
        severity = "high" if priority == "ALTA" else "medium" if priority == "MEDIA" else "low"
        candidate_map[key] = {
            "id": key,
            "misconception": key,
            "label": _taxonomy_label(key),
            "description": MISCONCEPTION_TAXONOMY[key]["description"],
            "students": affected,
            "questions": related_questions,
            "evidence_quotes": evidence_quotes,
            "severity": severity,
            "frequency": student_count,
            "question_count": question_count,
            "importance_score": importance_score,
            "priority": priority,
            "priority_score": priority_score,
            "error_rate": round(error_rate, 2),
            "direct_student_count": len(direct_ids),
            "indirect_student_count": indirect_count,
            "is_dominant": is_dominant,
        }

    clusters = sorted(candidate_map.values(), key=lambda item: (-int(item.get("is_dominant", False)), -item.get("importance_score", 0), -item.get("frequency", 0), item["label"]))
    dominant_clusters = [cluster for cluster in clusters if cluster.get("is_dominant")]

    forced_primary = _primary_misconception_from_questions(question_support, question_dominant)
    if forced_primary:
        content_signal = _derive_content_misconception(assessment, evaluations, forced_primary.get("questions", []))
        primary_misconception = _finalize_primary_misconception(
            assessment,
            evaluations,
            student_profiles,
            _promote_content_misconception(forced_primary, content_signal),
        )
        secondary = [cluster for cluster in clusters if cluster["id"] != forced_primary["id"]][:2]
        primary_misconception["secondary"] = secondary
        for cluster in clusters:
            evidence_map.append({"cluster_id": cluster["id"], "question_indexes": cluster["questions"], "student_names": cluster["students"], "evidence_quotes": cluster["evidence_quotes"]})
            severity_estimates.append({"cluster_id": cluster["id"], "severity": cluster["severity"], "impact": "high" if cluster["severity"] == "high" else "medium"})
        return clusters[:3], evidence_map, severity_estimates, primary_misconception, hidden_patterns

    if not dominant_clusters and clusters:
        strongest = clusters[0]
        if strongest.get("question_count", 0) >= 2 and strongest.get("frequency", 0) >= 2:
            strongest = {**strongest, "is_dominant": True, "severity": "high" if strongest.get("question_count", 0) >= 2 and strongest.get("frequency", 0) >= 3 else strongest.get("severity", "medium")}
            clusters[0] = strongest
            dominant_clusters = [strongest] + [cluster for cluster in clusters[1:] if cluster.get("is_dominant")]

    if not dominant_clusters:
        content_signal = _derive_content_misconception(assessment, evaluations, [])
        primary_misconception = {
            "misconception": None,
            "description": "La classe non mostra un errore concettuale ricorrente con frequenza sufficiente.",
            "students": [profile["student_name"] for profile in student_profiles if profile.get("student_name")],
            "questions": [],
            "severity": "low",
            "frequency": 0,
            "question_count": 0,
            "evidence_quotes": [],
            "label": "Nessuna misconcezione dominante",
            "importance_score": 0,
            "secondary": [],
            "content_misconception_summary": None,
        }
        if content_signal:
            primary_misconception["content_misconception_summary"] = content_signal.get("content_misconception_summary")
            primary_misconception["content_related_questions"] = content_signal.get("related_questions", [])
        if clusters:
            first_cluster = clusters[0]
            primary_misconception["label"] = first_cluster.get("label", "Nessuna misconcezione dominante")
            primary_misconception["description"] = first_cluster.get("description", "Errore ricorrente non classificato.")
            primary_misconception["questions"] = first_cluster.get("questions", [])
            primary_misconception["students"] = first_cluster.get("students", [])
            primary_misconception["severity"] = first_cluster.get("severity", "medium")
            primary_misconception["frequency"] = first_cluster.get("frequency", 0)
            primary_misconception["question_count"] = first_cluster.get("question_count", 0)
            primary_misconception["is_dominant"] = True
            primary_misconception["priority"] = "MEDIA"
            if first_cluster.get("frequency", 0) >= 3:
                primary_misconception["priority"] = "ALTA"
        if content_signal and not primary_misconception.get("questions"):
            primary_misconception["questions"] = content_signal.get("related_questions", [])
            primary_misconception["content_misconception_summary"] = content_signal.get("content_misconception_summary")
        primary_misconception = _finalize_primary_misconception(
            assessment,
            evaluations,
            student_profiles,
            _promote_content_misconception(primary_misconception, content_signal),
        )
        return clusters[:3], evidence_map, severity_estimates, primary_misconception, hidden_patterns

    for cluster in clusters:
        evidence_map.append({"cluster_id": cluster["id"], "question_indexes": cluster["questions"], "student_names": cluster["students"], "evidence_quotes": cluster["evidence_quotes"]})
        severity_estimates.append({"cluster_id": cluster["id"], "severity": cluster["severity"], "impact": "high" if cluster["severity"] == "high" else "medium"})

    primary = dominant_clusters[0]
    content_signal = _derive_content_misconception(assessment, evaluations, primary.get("questions", []))
    secondary = dominant_clusters[1:3]
    primary_misconception = {
        "misconception": primary["misconception"],
        "description": primary["description"],
        "students": primary["students"],
        "questions": primary["questions"],
        "severity": primary["severity"],
        "frequency": primary["frequency"],
        "question_count": primary.get("question_count", 0),
        "evidence_quotes": primary["evidence_quotes"],
        "label": primary["label"],
        "importance_score": primary["importance_score"],
        "secondary": secondary,
    }
    primary_misconception = _finalize_primary_misconception(
        assessment,
        evaluations,
        student_profiles,
        _promote_content_misconception(primary_misconception, content_signal),
    )
    return clusters[:3], evidence_map, severity_estimates, primary_misconception, hidden_patterns


def _student_profile(evaluations: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(evaluations) or 1
    counts = Counter(item["reasoning_type"] for item in evaluations)
    proportions = {key: round(value / total, 2) for key, value in counts.items()}
    correct_count = sum(1 for item in evaluations if item["correctness"] == "correct")
    correct_ratio = correct_count / total
    misconception_counts = Counter(
        key
        for key in (_normalize_misconception_key(item["misconception_type"]) for item in evaluations)
        if _is_specific_misconception_key(key)
    )
    dominant_misconception = misconception_counts.most_common(1)[0][0] if misconception_counts else None
    dominant_misconception_count = misconception_counts.get(dominant_misconception, 0) if dominant_misconception else 0
    dominant_reasoning = counts.most_common(1)[0][0] if counts else "confused / incomplete"
    reasoning_score = sum(_answer_points(item["reasoning_type"]) * float(item.get("confidence", 1)) for item in evaluations)
    score = max(0, min(100, round((reasoning_score / total) * 100)))
    repeated_misconception = bool(dominant_misconception and dominant_misconception_count >= 2)
    correct_dominant = counts.get("correct reasoning", 0) > max(
        counts.get("superficial", 0),
        counts.get("confused / incomplete", 0) + counts.get("guessing", 0),
        dominant_misconception_count,
    )
    misconception_dominant = repeated_misconception and dominant_misconception_count > max(
        counts.get("correct reasoning", 0),
        counts.get("superficial", 0),
        counts.get("confused / incomplete", 0) + counts.get("guessing", 0),
    )
    superficial_dominant = counts.get("correct reasoning", 0) >= max(
        counts.get("superficial", 0),
        counts.get("confused / incomplete", 0) + counts.get("guessing", 0),
        dominant_misconception_count,
    ) and correct_ratio >= 0.5

    if misconception_dominant:
        group = "misconception"
        label = _clean_label(_taxonomy_label(dominant_misconception), "errore concettuale")
        summary = "Mostra un errore concettuale dominante." if label.lower() == "errore concettuale" else f"Mostra l'errore concettuale dominante: {label.lower()}."
    elif correct_dominant and correct_ratio >= 0.8:
        group = "strong"
        summary = "Ragionamento corretto e stabile, con spiegazioni coerenti."
    elif superficial_dominant:
        group = "superficial"
        summary = "Risposte corrette prevalenti, ma spiegazioni ancora troppo brevi o deboli."
    else:
        group = "confused"
        if counts.get("correct reasoning", 0) or counts.get("superficial", 0):
            summary = "Le risposte oscillano tra correttezza parziale e incertezza, senza un pattern concettuale stabile."
        else:
            summary = "Il ragionamento è incerto, frammentato o non ancora stabile."
    return {
        "group": group,
        "summary": summary,
        "dominant_misconception": dominant_misconception,
        "dominant_misconception_active": misconception_dominant,
        "reasoning_proportions": proportions,
        "reasoning_counts": {ANSWER_REASONING_LABELS.get(key, key): value for key, value in counts.items()},
        "correct_count": correct_count,
        "correct_ratio": round(correct_ratio, 2),
        "misconception_counts": {key: value for key, value in misconception_counts.items()},
        "dominant_misconception_count": dominant_misconception_count,
        "confidence": round(sum(item["confidence"] for item in evaluations) / total, 2),
        "score": score,
        "reasoning_dominant": dominant_reasoning,
    }


def _build_class_snapshot(student_profiles: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(student_profiles) or 1
    counts = Counter(profile.get("group") or profile.get("reasoning_profile") for profile in student_profiles)
    return {
        "strong_understanding": round((counts.get("strong", 0) / total) * 100),
        "superficial_understanding": round((counts.get("superficial", 0) / total) * 100),
        "misconception": round((counts.get("misconception", 0) / total) * 100),
        "confused": round((counts.get("confused", 0) / total) * 100),
        "student_count": len(student_profiles),
    }


def cluster_students(assessment: dict[str, Any], student_profiles: list[dict[str, Any]]) -> list[dict[str, Any]]:
    buckets = {
        "strong": [],
        "superficial": [],
        "misconception": [],
        "confused": [],
    }
    misconception_labels = []
    for profile in student_profiles:
        group = profile.get("group") if profile.get("group") in buckets else "confused"
        buckets[group].append(profile)
        if profile.get("group") == "misconception" and profile.get("dominant_misconception"):
            misconception_labels.append(profile["dominant_misconception"])

    main_misconception = _clean_label(_taxonomy_label(Counter(misconception_labels).most_common(1)[0][0]) if misconception_labels else None, "Errore concettuale")

    cluster_specs = [
        ("strong", "Comprensione solida", "Ragionamento corretto e coerente.", "Spiegazioni precise e stabili."),
        ("superficial", "Comprensione superficiale", "Risposte spesso corrette ma con giustificazioni deboli.", "Serve rendere esplicito il perché delle risposte."),
        (
            "misconception",
            "Errore concettuale",
            "Gli studenti condividono lo stesso errore concettuale dominante." if main_misconception == "Errore concettuale" else f"Gli studenti condividono lo stesso errore concettuale dominante: {main_misconception}.",
            main_misconception,
        ),
        ("confused", "Comprensione incerta", "Le risposte sono incomplete, esitanti o non stabili.", "Serve guidare il ragionamento passo dopo passo."),
    ]

    ordered = []
    for key, label, description, main_issue in cluster_specs:
        students = [profile["student_name"] for profile in buckets[key]]
        ordered.append(
            {
                "group_name": label,
                "students": students,
                "students_label": ", ".join(students) if students else "Classe intera",
                "description": description,
                "main_issue": main_issue,
                "reasoning_type": key,
            }
        )
    return ordered


def plan_teacher_actions(
    assessment: dict[str, Any],
    primary_misconception: dict[str, Any],
    misconception_clusters: list[dict[str, Any]],
    student_clusters: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    misconception_label = _clean_label(
        primary_misconception.get("label") or _taxonomy_label(primary_misconception.get("misconception")),
        "Nessuna misconcezione dominante",
    )
    misconception_students = sorted(
        {
            cluster_student
            for cluster in student_clusters
            if cluster.get("reasoning_type") in {"misconception", "confused"}
            for cluster_student in cluster.get("students", [])
            if cluster_student
        }
    )
    misconception_only_students = sorted(
        {
            cluster_student
            for cluster in student_clusters
            if cluster.get("reasoning_type") == "misconception"
            for cluster_student in cluster.get("students", [])
            if cluster_student
        }
    )
    misconception_questions = primary_misconception.get("questions", [])
    content_summary = str(primary_misconception.get("content_misconception_summary") or "").strip()
    if not content_summary:
        content_summary = _clean_label(primary_misconception.get("label"), "Misconception di contenuto da chiarire")
    if content_summary:
        misconception_label = content_summary
    content_related_questions = primary_misconception.get("content_related_questions") or misconception_questions
    ready_example = str(primary_misconception.get("content_ready_example") or "").strip()
    content_evidence_quotes = primary_misconception.get("content_evidence_quotes") or primary_misconception.get("evidence_quotes") or []

    target_students = sorted({*(primary_misconception.get("students") or [])})
    error_type_key = _infer_universal_error_type(primary_misconception)
    error_type_label = UNIVERSAL_ERROR_TYPES.get(error_type_key, UNIVERSAL_ERROR_TYPES["incomplete_reasoning"])

    if content_summary and error_type_key in {"incomplete_reasoning", "mechanical_application"}:
        lower_summary = _normalize_text(content_summary)
        if any(token in lower_summary for token in ["confond", "scambia", "opposto", "adiacente", "seno", "coseno", "numeratore", "denominatore"]):
            error_type_key = "concept_confusion"
            error_type_label = UNIVERSAL_ERROR_TYPES[error_type_key]
        elif any(token in lower_summary for token in ["passaggio", "ordine", "algoritmo", "procedura", "rapporto sbagliato"]):
            error_type_key = "procedural_error"
            error_type_label = UNIVERSAL_ERROR_TYPES[error_type_key]

    primary_action = _build_topic_grounded_intervention(
        assessment,
        error_type_key,
        content_summary,
        ready_example,
        content_evidence_quotes,
        content_related_questions,
        target_students,
        15,
    )
    primary_action["priority"] = primary_misconception.get("priority")
    primary_action["se_non_intervieni"] = _consequence_if_not_intervened(content_summary, error_type_label)
    primary_action["domani_in_classe"] = _domani_in_classe_line(content_summary, primary_action.get("varianti_misconception", []))
    secondary_action = _build_short_follow_up(
        assessment,
        error_type_key,
        content_summary,
        ready_example,
        content_evidence_quotes,
        content_related_questions,
        target_students,
    )

    action_plan = [primary_action, secondary_action]
    reteaching_strategy = {
        **primary_action,
        "main_misconception": misconception_label,
        "content_misconception_summary": content_summary,
        "related_questions": misconception_questions,
        "error_type": error_type_label,
        "priority": primary_misconception.get("priority"),
        "perche_succede_questo_errore": primary_action.get("perche_succede_questo_errore"),
    }
    return action_plan, reteaching_strategy


def generate_recovery_activity(
    assessment: dict[str, Any],
    clusters: list[dict[str, Any]],
    student_groups: list[dict[str, Any]],
    primary_misconception: dict[str, Any],
) -> dict[str, Any]:
    content_summary = str(primary_misconception.get("content_misconception_summary") or "").strip()
    target = content_summary or (clusters[0]["label"] if clusters else "Nessuna misconcezione dominante")
    questions = assessment.get("questions", [])
    prompt_questions = [f"Q{question.get('index')}: {question.get('text', '').strip()}" for question in questions[:3] if question.get("text")]
    while len(prompt_questions) < 3:
        prompt_questions.append("Item della verifica corrente")

    return {
        "objective": f"Consolidare la correzione della misconcezione: {target}.",
        "instructions_for_teacher": "Riusa due item reali della verifica, guida il confronto tra risposta errata e corretta, poi chiudi con verifica rapida individuale.",
        "levels": [
            {
                "label": "Supporto",
                "focus": f"Rendere esplicito il criterio corretto legato a: {target}.",
                "items": [
                    f"Riprendi {prompt_questions[0]} e chiedi quale informazione e decisiva.",
                    f"Confronta due risposte su {prompt_questions[1]}: individua quale passaggio genera l'errore.",
                    "Fai riformulare la regola corretta in una frase breve.",
                ],
            },
            {
                "label": "Consolidamento",
                "focus": "Applicare la stessa correzione su un item analogo.",
                "items": [
                    f"Proponi una variante di {prompt_questions[1]} con dati diversi.",
                    f"Chiedi di motivare la scelta della strategia su {prompt_questions[2]}.",
                    "Verifica in coppia: il criterio e stato applicato senza contraddizioni?",
                ],
            },
            {
                "label": "Estensione",
                "focus": "Trasferire il criterio in un contesto nuovo della stessa unita.",
                "items": [
                    "Costruisci un nuovo item breve mantenendo lo stesso nodo concettuale.",
                    "Chiedi agli studenti di risolverlo e spiegare perche non commettono l'errore iniziale.",
                    "Chiudi con auto-check: quale segnale ti avvisa che stai ricadendo nell'errore?",
                ],
            },
        ],
        "target_misconception": target,
    }
