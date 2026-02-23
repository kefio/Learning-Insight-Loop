from __future__ import annotations

from typing import Any


def _severity_it(value: str | None) -> str:
    return {"high": "ALTA", "medium": "MEDIA", "low": "BASSA"}.get(value or "", value or "N/D")


def _students_text(cluster: dict[str, Any]) -> str:
    if cluster.get("students_label"):
        return cluster["students_label"]
    students = cluster.get("students") or []
    return ", ".join(students) if students else "Classe intera"


def build_markdown_report(
    run,
    assessment: dict[str, Any],
    class_snapshot: dict[str, Any],
    student_profiles: list[dict[str, Any]],
    question_summaries: list[dict[str, Any]],
    misconception_clusters: list[dict[str, Any]],
    primary_misconception: dict[str, Any],
    secondary_misconceptions: list[dict[str, Any]],
    hidden_patterns: list[dict[str, Any]],
    evidence_map: list[dict[str, Any]],
    severity_estimates: list[dict[str, Any]],
    student_groups: list[dict[str, Any]],
    action_plan: list[dict[str, Any]],
    suggested_reteaching_strategy: dict[str, Any],
    recovery_activity: dict[str, Any],
) -> str:
    lines = [
        f"# {assessment['title']}",
        "",
        f"- Materia: {assessment.get('subject', run.subject)}",
        f"- Classe: {assessment.get('class_name', run.class_name)}",
        f"- Obiettivo: {assessment.get('learning_objective', run.learning_objective)}",
        "",
        "## Quadro Di Classe",
        "",
        f"- Comprensione solida: {class_snapshot.get('strong_understanding', 0)}%",
        f"- Comprensione superficiale: {class_snapshot.get('superficial_understanding', 0)}%",
        f"- Errore concettuale: {class_snapshot.get('misconception', 0)}%",
        f"- Comprensione incerta: {class_snapshot.get('confused', 0)}%",
        "",
        "| Studente | Profilo di ragionamento | Punteggio | Punto critico |",
        "| --- | --- | ---: | --- |",
    ]
    for item in student_profiles:
        lines.append(f"| {item['student_name']} | {item.get('reasoning_profile_it') or item['reasoning_profile']} | {item['understanding_score']} | {item['summary']} |")
    lines.extend(["", "## Errore Concettuale Principale", ""])
    lines.extend([
        f"**{primary_misconception.get('label') or 'Nessuna misconcezione dominante'}**",
        primary_misconception.get("description", ""),
        f"- Tipo di errore: {primary_misconception.get('error_type') or 'Non classificato'}",
        f"- Misconception di contenuto: {primary_misconception.get('content_misconception_summary') or 'Non definita'}",
        f"- Studenti: {', '.join(primary_misconception.get('students', [])) or 'Classe intera'}",
        f"- Domande: {', '.join('Q' + str(q) for q in primary_misconception.get('questions', [])) or 'Nessuna'}",
        f"- Priorità: {primary_misconception.get('priority') or _severity_it(primary_misconception.get('severity'))}",
        "",
    ])
    if secondary_misconceptions:
        lines.extend(["## Errori Secondari", ""])
        for item in secondary_misconceptions[:2]:
            lines.extend([
                f"- {item.get('label')}",
                f"  {item.get('description')}",
            ])
        lines.append("")
    if hidden_patterns:
        lines.extend(["## Pattern A Bassa Frequenza Nascosti", "", f"- {len(hidden_patterns)} pattern non mostrati nel report dettagliato.", ""])
    lines.extend(["## Analisi Domande", ""])
    for item in question_summaries:
        lines.extend(
            [
                f"### Q{item['question_index']}",
                item["question_text"],
                f"- Corrette: {item['correct_rate']}%",
                f"- Errate: {item['incorrect_rate']}%",
                f"- Incerte: {item['unclear_rate']}%",
                f"- Ragionamento prevalente: {item['dominant_reasoning_type']}",
                f"- Errore prevalente: {item['dominant_misconception'] or 'Nessuno'}",
                f"- Lettura didattica: {item['diagnostic_note']}",
                "",
            ]
        )
    lines.extend(["## Mappa Degli Errori Concettuali", ""])
    for cluster in misconception_clusters:
        lines.extend(
            [
                f"### {cluster['label']}",
                cluster["description"],
                f"- Studenti: {_students_text(cluster)}",
                f"- Domande: {', '.join('Q' + str(q) for q in cluster['questions']) or 'Nessuna'}",
                f"- Frequenza: {cluster.get('frequency', 0)}",
                f"- Priorità: {_severity_it(cluster['severity'])}",
                "",
            ]
        )
    lines.extend(["## Cluster Studenti", ""])
    for cluster in student_groups:
        lines.extend(
            [
                f"### {cluster['group_name']}",
                cluster["description"],
                f"- Punto critico: {cluster['main_issue']}",
                f"- Studenti: {_students_text(cluster)}",
                "",
            ]
        )
    lines.extend(["## Piano Di Azione Docente", ""])
    for item in action_plan:
        if item.get("is_short_follow_up"):
            lines.extend([
                f"### {item['title']}",
                item.get("objective", "Obiettivo non specificato"),
                f"- Prompt: {item.get('teacher_prompt', [''])[0]}",
                f"- Verifica: {item.get('fast_exit_check', [''])[0]}",
                f"- Domani in classe: {item.get('domani_in_classe', '')}",
                "",
            ])
            continue
        lines.extend(
            [
                f"### {item['title']}",
                item.get("objective", "Obiettivo non specificato"),
                "",
            ]
        )
        if item.get("error_type"):
            lines.append(f"**Tipo di errore:** {item['error_type']}")
            lines.append("")
        if item.get("priority"):
            lines.append(f"**Priorità:** {item['priority']}")
            lines.append("")
        if item.get("content_misconception_summary"):
            lines.append(f"**Misconception di contenuto:** {item['content_misconception_summary']}")
            lines.append("")
        if item.get("varianti_misconception"):
            lines.append(f"**Varianti usate:** {', '.join(item['varianti_misconception'])}")
            lines.append("")
        if item.get("why_this_helps"):
            lines.append(f"**Perché aiuta:** {item['why_this_helps']}")
            lines.append("")
        if item.get("ready_to_use_example"):
            lines.append(f"**Esempio concreto del tema:** {item['ready_to_use_example']}")
            lines.append("")
        if item.get("concrete_example"):
            lines.append(f"**Esempio concreto dal dataset:** {item['concrete_example']}")
            lines.append("")
        if item.get("board_text"):
            lines.append("**Cosa scrive il docente alla lavagna:**")
            for line in item["board_text"]:
                lines.append(f"- {line}")
            lines.append("")
        if item.get("expected_student_say"):
            lines.append("**Cosa diranno gli studenti:**")
            for line in item["expected_student_say"]:
                lines.append(f"- {line}")
            lines.append("")
        if item.get("teacher_reaction_steps"):
            lines.append("**Come reagisce il docente:**")
            for line in item["teacher_reaction_steps"]:
                lines.append(f"- {line}")
            lines.append("")
        if item.get("perche_succede_questo_errore"):
            lines.append(f"**Perché succede questo errore:** {item['perche_succede_questo_errore']}")
            lines.append("")
        if item.get("steps"):
            lines.append("**Passi in aula:**")
            for si, step in enumerate(item["steps"], 1):
                lines.append(f"{si}. {step.get('instruction', '')}")
                if step.get("prompt"):
                    lines.append(f"   - Domanda: {step['prompt']}")
            lines.append("")
        if item.get("teacher_questions"):
            lines.append("**Domande del docente:**")
            for q in item["teacher_questions"]:
                lines.append(f"- {q}")
            lines.append("")
        if item.get("key_question"):
            lines.append(f"**Domanda chiave:** {item['key_question']}")
            lines.append("")
        if item.get("what_to_observe"):
            lines.append("**Cosa osservare:**")
            for obs in item["what_to_observe"]:
                lines.append(f"- {obs}")
            lines.append("")
        if item.get("typical_error_to_correct"):
            lines.append(f"**Errore tipico da correggere:** {item['typical_error_to_correct']}")
            lines.append("")
        if item.get("se_non_intervieni"):
            lines.append(f"**Se non intervieni:** {item['se_non_intervieni']}")
            lines.append("")
        if item.get("domani_in_classe"):
            lines.append(f"**Domani in classe:** {item['domani_in_classe']}")
            lines.append("")
        if item.get("fast_exit_check"):
            lines.append("**Verifica lampo:**")
            for check in item["fast_exit_check"]:
                lines.append(f"- {check}")
            lines.append("")
        if item.get("teacher_prompt"):
            lines.append("**Prompt del docente:**")
            for prompt in item["teacher_prompt"]:
                lines.append(f"- {prompt}")
            lines.append("")
        if item.get("simulazione_in_aula"):
            sim = item["simulazione_in_aula"]
            lines.append("**Simulazione in aula:**")
            for line in sim.get("teacher_action", []):
                lines.append(f"- Azione docente: {line}")
            for line in sim.get("expected_student_mistakes", []):
                lines.append(f"- Errore atteso: {line}")
            for line in sim.get("correction_flow", []):
                lines.append(f"- Flusso di correzione: {line}")
            lines.append("")
        if item.get("target_students"):
            lines.append(f"**Destinatari:** {', '.join(item['target_students']) or 'Classe intera'}")
        lines.append(f"**Durata:** {item.get('duration_minutes', 10)} minuti")
        lines.append("")

    lines.extend(["## Riepilogo Operativo", ""])
    summary_line = _generate_summary_line(class_snapshot, primary_misconception)
    lines.append(f"**{summary_line}**")
    lines.append("")

    return "\n".join(lines).strip() + "\n"


_USED_MISCONCEPTIONS: set[str] = set()


def _normalize_for_comparison(text: str) -> str:
    return " ".join(text.lower().split())


def _generate_variation(base_text: str, index: int) -> str:
    variations = {
        "confusione tra seno e coseno": [
            "confusione trigometrica",
            "scambio tra rapporti",
            "errore sui rapporti angolari",
        ],
        "uso errato dei rapporti trigonometrici": [
            "applicazione scorretta delle funzioni",
            "calcolo errato degli angoli",
            "inversione dei rapporti",
        ],
    }
    base_key = _normalize_for_comparison(base_text)
    if base_key in variations:
        vars_list = variations[base_key]
        if index < len(vars_list):
            return vars_list[index]
    return base_text


def _check_repetition(text: str, used_texts: set[str], max_count: int = 2) -> tuple[bool, set[str]]:
    normalized = _normalize_for_comparison(text)
    if normalized in used_texts:
        return True, used_texts
    return False, used_texts | {normalized}


def _extract_topic_keywords(questions: list[dict[str, Any]]) -> set[str]:
    keywords = set()
    forbidden_patterns = {
        "trigonometry": {"frazione", "denominatore", "numeratore", "divisone", "parte di"},
        "fractions": {"seno", "coseno", "tangente", "angolo", "triangolo", "ipotenusa"},
    }
    for q in questions:
        text = str(q.get("text", "")).lower()
        for domain, forbidden in forbidden_patterns.items():
            for word in forbidden:
                if word in text:
                    keywords.add(word)
    return keywords


def _is_domain_leakage(text: str, current_topic: str, forbidden_keywords: set[str]) -> bool:
    text_lower = text.lower()
    for keyword in forbidden_keywords:
        if keyword in text_lower:
            return True
    return False


def _validate_student_targeting(students: list[str], clusters: list[dict[str, Any]]) -> bool:
    if not students:
        return False
    if len(students) == 1 and "nessuno" in str(students).lower():
        return False
    return True


def _generate_summary_line(class_snapshot: dict[str, Any], primary_misconception: dict[str, Any]) -> str:
    misconception_percent = class_snapshot.get("misconception", 0)
    confused_percent = class_snapshot.get("confused", 0)
    total_affected = misconception_percent + confused_percent

    primary_label = primary_misconception.get("label", "")
    content_summary = primary_misconception.get("content_misconception_summary", "")

    if total_affected >= 50:
        if content_summary:
            return f"La maggior parte della classe mostra: {content_summary[:80]}."
        return f"La maggior parte della classe ha difficoltà con: {primary_label}."
    elif total_affected >= 30:
        if content_summary:
            return f"Una parte significativa della classe mostra: {content_summary[:80]}."
        return f"Alcuni studenti mostrano: {primary_label}."
    elif content_summary:
        return f"Alcuni studenti mostrano difficoltà con: {content_summary[:80]}."
    return f"La classe mostra margini di miglioramento in {primary_label}."


def run_consistency_check(
    primary_misconception: dict[str, Any],
    action_plan: list[dict[str, Any]],
    class_snapshot: dict[str, Any],
    question_summaries: list[dict[str, Any]],
) -> tuple[bool, list[str]]:
    issues = []

    error_rate = primary_misconception.get("error_rate", 0)
    priority = primary_misconception.get("priority", "BASSA")
    if error_rate >= 0.5 and priority != "ALTA":
        issues.append(f"PRIORITY VIOLATION: error_rate={error_rate} ma priority={priority} (dovrebbe essere ALTA)")
    elif error_rate >= 0.3 and priority not in {"ALTA", "MEDIA"}:
        issues.append(f"PRIORITY VIOLATION: error_rate={error_rate} ma priority={priority}")

    students = primary_misconception.get("students", [])
    if not students or (len(students) >= 20 and "nessuno" in str(students).lower()):
        issues.append("TARGETING VIOLATION: studenti non selezionati correttamente")

    misconceptions = set()
    for item in action_plan:
        summary = item.get("content_misconception_summary", "")
        if summary:
            if summary in misconceptions:
                issues.append(f"REPETITION VIOLATION: '{summary[:30]}...' ripetuto")
            misconceptions.add(summary)

    misconception_label = primary_misconception.get("label", "")
    if "nessuna" in misconception_label.lower() and misconceptions:
        issues.append("MISCONCEPTION VIOLATION: label 'nessuna misconcezione' con evidenze disponibili")

    if action_plan:
        first_action = action_plan[0]
        error_type = first_action.get("error_type", "")
        intervention_obj = first_action.get("objective", "")
        if error_type and error_type not in intervention_obj:
            issues.append("INTERVENTION QUALITY: intervento non allineato con tipo di errore")

    return len(issues) == 0, issues