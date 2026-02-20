from __future__ import annotations

from typing import Any


def _severity_it(value: str | None) -> str:
    return {"high": "ALTA", "medium": "MEDIA", "low": "BASSA"}.get(value or "", value or "N/D")


def _students_text(cluster: dict[str, Any]) -> str:
    if cluster.get("students_label"):
        return cluster["students_label"]
    students = cluster.get("students") or []
    return ", ".join(students) if students else "nessuno studente in questo gruppo"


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
        f"**{primary_misconception.get('label') or 'Nessun errore concettuale dominante'}**",
        primary_misconception.get("description", ""),
        f"- Studenti: {', '.join(primary_misconception.get('students', [])) or 'nessuno studente in questo gruppo'}",
        f"- Domande: {', '.join('Q' + str(q) for q in primary_misconception.get('questions', [])) or 'Nessuna'}",
        f"- Priorità: {_severity_it(primary_misconception.get('severity'))}",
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
        lines.extend(
            [
                f"### {item['title']}",
                item["rationale"],
                f"- Modalità: {item['suggested_format']}",
                f"- Destinatari: {', '.join(item['target_students']) or 'Classe intera'}",
                f"- Durata: {item['duration_minutes']} minuti",
                "",
            ]
        )
    lines.extend(["## Strategia Di Recupero Suggerita", "", suggested_reteaching_strategy["rationale"], "", suggested_reteaching_strategy["suggested_format"], ""])
    lines.extend(["## Attività Di Recupero", "", recovery_activity["objective"], "", recovery_activity["instructions_for_teacher"], ""])
    for level in recovery_activity["levels"]:
        lines.extend([f"### {level['label']}", level["focus"]])
        for item in level["items"]:
            lines.append(f"- {item}")
        lines.append("")
    return "\n".join(lines).strip() + "\n"
