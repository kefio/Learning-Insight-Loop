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
from apps.ingestion.fixtures import fixture_assessment
from apps.ingestion.pdf import extract_student_submission_from_pdf
from apps.ingestion.sample_pdf import generate_sample_pdf_bytes_for_student
from apps.reports.formatting import build_markdown_report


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
    if cleaned in {"Errore concettuale dominante", "Ragionamento misto o incoerente", "Nessun errore concettuale dominante"}:
        return fallback
    return cleaned


def _is_specific_misconception_key(key: str | None) -> bool:
    return bool(key and key not in {"superficial_no_reasoning", "mixed_inconsistent"})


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
            "confidence": round(float(llm_result["confidence"]), 2),
        }
    return _fallback_answer_evaluation(question, answer_text, student_name)


def create_run_from_uploads(*, subject: str, class_name: str, learning_objective: str, uploaded_files: list[Any]) -> AnalysisRun:
    filenames = [file.name for file in uploaded_files]
    run = _create_run(
        subject,
        class_name,
        learning_objective,
        pdf_filename=", ".join(filenames),
        source_files=filenames,
    )
    try:
        submissions = []
        for index, uploaded_file in enumerate(uploaded_files, start=1):
            run.pdf_file.save(uploaded_file.name, uploaded_file, save=True)
            extracted = extract_student_submission_from_pdf(
                Path(run.pdf_file.path),
                student_label=f"Studente {index}",
                fallback_to_fixture=settings.DEMO_FALLBACK_TO_FIXTURE,
            )
            submissions.append(extracted)
            _append_trace(run, "DocumentIngestionAgent", "completed", extracted["summary"])
        run.document = {
            "page_count": len(uploaded_files),
            "document_pages": [],
            "raw_extraction": {
                "source": "batch-upload",
                "source_files": filenames,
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
        run.progress = 18
        run.save()
    except Exception as exc:  # noqa: BLE001
        run.status = AnalysisRun.Status.FAILED
        run.errors = [str(exc)]
        _append_trace(run, "DocumentIngestionAgent", "failed", str(exc))
        run.save()
    return run


def create_sample_run() -> AnalysisRun:
    sample_files = []
    students = [item["display_name"] for item in fixture_assessment()["students"]]
    for student_name in students:
        sample_files.append((student_name, generate_sample_pdf_bytes_for_student(student_name)))
    from django.core.files.base import ContentFile

    run = _create_run("Matematica", "1A", "Comprendere le frazioni equivalenti", pdf_filename="sample_batch", source_files=[f"{name}.pdf" for name in students])
    submissions = []
    for index, (student_name, pdf_bytes) in enumerate(sample_files, start=1):
        uploaded = ContentFile(pdf_bytes)
        uploaded.name = f"{student_name.lower()}.pdf"
        run.pdf_file.save(uploaded.name, uploaded, save=True)
        extracted = extract_student_submission_from_pdf(Path(run.pdf_file.path), student_label=student_name, fallback_to_fixture=True)
        submissions.append(extracted)
        _append_trace(run, "DocumentIngestionAgent", "completed", extracted["summary"])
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
    run.progress = 18
    run.save()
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
    _simulate_progress(run, "TeacherActionAgent", AnalysisRun.Status.RUNNING, 90, "Piano didattico centrato sulla misconcezione principale preparato.")
    time.sleep(0.4)

    recovery_activity = generate_recovery_activity(assessment, misconception_clusters, student_clusters)
    _simulate_progress(run, "RecoveryGeneratorAgent", AnalysisRun.Status.RUNNING, 96, "Attività di recupero differenziata pronta.")
    time.sleep(0.3)

    class_snapshot = _build_class_snapshot(student_profiles)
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
        f"Errore concettuale principale: {_clean_label(primary_misconception.get('label'), 'Nessun errore concettuale dominante')}.",
        "Le raccomandazioni partono dal ragionamento osservato, non solo dalla correttezza.",
        "I gruppi studenti distinguono comprensione solida, superficiale, errore concettuale e comprensione incerta.",
    ]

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
        affected_ids = sorted({sid for support in supports for sid in support["student_ids"] if sid})
        affected = sorted({student for support in supports for student in support["students"]})
        student_count = len(affected_ids)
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
        importance_score = (student_count * MISCONCEPTION_TAXONOMY[key]["severity_weight"]) + (question_count * 2)
        severity = "high" if question_count >= 2 and student_count >= 3 else "medium"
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
            "is_dominant": is_dominant,
        }

    clusters = sorted(candidate_map.values(), key=lambda item: (-int(item.get("is_dominant", False)), -item.get("importance_score", 0), -item.get("frequency", 0), item["label"]))
    dominant_clusters = [cluster for cluster in clusters if cluster.get("is_dominant")]

    forced_primary = _primary_misconception_from_questions(question_support, question_dominant)
    if forced_primary:
        primary_misconception = forced_primary
        secondary = [cluster for cluster in clusters if cluster["id"] != forced_primary["id"]][:2]
        primary_misconception["secondary"] = secondary
        for cluster in clusters:
            evidence_map.append({"cluster_id": cluster["id"], "question_indexes": cluster["questions"], "student_names": cluster["students"], "evidence_quotes": cluster["evidence_quotes"]})
            severity_estimates.append({"cluster_id": cluster["id"], "severity": cluster["severity"], "impact": "high" if cluster["severity"] == "high" else "medium"})
        return clusters[:3], evidence_map, severity_estimates, primary_misconception, hidden_patterns

    if not dominant_clusters and clusters:
        # Promote the strongest recurring pattern when it spans multiple questions, even if the student count is near the threshold.
        strongest = clusters[0]
        if strongest.get("question_count", 0) >= 2 and strongest.get("frequency", 0) >= 2:
            strongest = {**strongest, "is_dominant": True, "severity": "high" if strongest.get("question_count", 0) >= 2 and strongest.get("frequency", 0) >= 3 else strongest.get("severity", "medium")}
            clusters[0] = strongest
            dominant_clusters = [strongest] + [cluster for cluster in clusters[1:] if cluster.get("is_dominant")]

    if not dominant_clusters:
        primary_misconception = {
            "misconception": None,
            "description": "La classe non mostra un errore concettuale ricorrente con frequenza sufficiente.",
            "students": [],
            "questions": [],
            "severity": "low",
            "frequency": 0,
            "question_count": 0,
            "evidence_quotes": [],
            "label": "Nessun errore concettuale dominante",
            "importance_score": 0,
            "secondary": [],
        }
        return clusters[:3], evidence_map, severity_estimates, primary_misconception, hidden_patterns

    for cluster in clusters:
        evidence_map.append({"cluster_id": cluster["id"], "question_indexes": cluster["questions"], "student_names": cluster["students"], "evidence_quotes": cluster["evidence_quotes"]})
        severity_estimates.append({"cluster_id": cluster["id"], "severity": cluster["severity"], "impact": "high" if cluster["severity"] == "high" else "medium"})

    primary = dominant_clusters[0]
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
                "students_label": ", ".join(students) if students else "nessuno studente in questo gruppo",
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
    misconception_label = _clean_label(_taxonomy_label(primary_misconception.get("misconception")), "Nessun errore concettuale dominante")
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

    if primary_misconception.get("misconception") == "compare_absolute_numbers":
        primary_action = {
            "title": "Confronto visivo tra frazioni",
            "why": f"Gli studenti confrontano i numeri assoluti invece del rapporto, quindi serve rendere visibile la quantità rappresentata da ogni frazione.",
            "how": "Usare modelli ad area e linee dei numeri per mostrare che numeri diversi possono rappresentare la stessa quantità.",
        }
        secondary_actions = [
            "Chiedere di normalizzare i denominatori prima del confronto.",
            "Far verbalizzare in coppia perché il valore non coincide con il numero più grande sopra o sotto.",
        ]
    elif primary_misconception.get("misconception") == "weak_fraction_definition":
        primary_action = {
            "title": "Rafforzare il significato di frazione",
            "why": "La definizione è debole, quindi gli studenti vedono la notazione ma non il significato di parte di un intero.",
            "how": "Lavorare con modelli concreti, frazioni disegnate e frasi-stimolo che uniscano simbolo e significato.",
        }
        secondary_actions = [
            "Chiedere di identificare numeratore, denominatore e intero in più rappresentazioni.",
            "Verificare il passaggio dal disegno al simbolo e viceversa.",
        ]
    elif primary_misconception.get("misconception") == "cannot_visualize_fraction":
        primary_action = {
            "title": "Collegare simbolo e rappresentazione",
            "why": "La difficoltà è nel trasformare la frazione in una figura o in una parte concreta.",
            "how": "Partire da immagini, tabelle e manipolazione guidata prima del simbolo astratto.",
        }
        secondary_actions = [
            "Far colorare, etichettare e descrivere la stessa frazione in più modi.",
            "Usare il confronto tra rappresentazioni equivalenti.",
        ]
    else:
        primary_action = {
            "title": "Intervenire sull'errore concettuale principale",
            "why": primary_misconception.get("description", "L'errore concettuale principale ostacola la comprensione complessiva."),
            "how": "Usare esempi guidati, confronto esplicito e spiegazione metacognitiva.",
        }
        secondary_actions = [
            "Riprendere l'errore con un esempio risolto insieme alla classe.",
            "Chiedere agli studenti di spiegare il ragionamento con parole proprie.",
        ]

    action_plan = [
        {
            "title": primary_action["title"],
            "rationale": primary_action["why"],
            "suggested_format": primary_action["how"],
            "target_students": misconception_only_students or misconception_students,
            "duration_minutes": 15,
        },
        {
            "title": "Secondo intervento mirato",
            "rationale": secondary_actions[0],
            "suggested_format": "Discussione guidata e verifica immediata",
            "target_students": misconception_only_students or misconception_students,
            "duration_minutes": 10,
        },
    ]
    reteaching_strategy = {
        "title": primary_action["title"],
        "rationale": primary_action["why"],
        "suggested_format": primary_action["how"],
        "target_students": misconception_only_students or misconception_students,
        "duration_minutes": 15,
        "main_misconception": misconception_label,
        "related_questions": misconception_questions,
    }
    return action_plan, reteaching_strategy


def generate_recovery_activity(assessment: dict[str, Any], clusters: list[dict[str, Any]], student_groups: list[dict[str, Any]]) -> dict[str, Any]:
    target = clusters[0]["label"] if clusters else "Nessun errore concettuale dominante"
    return {
        "objective": f"Rafforzare il significato di frazione ed equivalenza partendo da: {target}.",
        "instructions_for_teacher": "Consegna un modello visivo, guida una comparazione esplicita e chiedi una giustificazione breve prima della verifica finale.",
        "levels": [
            {
                "label": "Supporto",
                "focus": "Colora la parte richiesta e nomina numeratore e denominatore.",
                "items": ["Disegna 1/2 su un rettangolo.", "Colora 2/5 di un cerchio.", "Indica quale parte è il denominatore."],
            },
            {
                "label": "Consolidamento",
                "focus": "Trova frazioni equivalenti e spiega il perché.",
                "items": ["Scrivi due frazioni equivalenti a 1/2.", "Completa: 2/4 = ___/8.", "Spiega perché 4/8 è uguale a 1/2."],
            },
            {
                "label": "Estensione",
                "focus": "Confronta e giustifica il confronto tra frazioni diverse.",
                "items": ["Confronta 3/4 e 2/3 con un denominatore comune.", "Spiega in una frase perché 3/4 è maggiore.", "Crea una tua coppia di frazioni equivalenti."],
            },
        ],
        "target_misconception": target,
    }
