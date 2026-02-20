from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from django.conf import settings
from openai import OpenAI
from pypdf import PdfReader

from apps.ingestion.fixtures import fixture_assessment


OPENAI_MODEL = "gpt-4o-mini"

SUBMISSION_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "title": {"type": "string"},
        "subject": {"type": "string"},
        "class_name": {"type": "string"},
        "learning_objective": {"type": "string"},
        "student_display_name": {"type": "string"},
        "questions": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "id": {"type": "string"},
                    "index": {"type": "integer"},
                    "text": {"type": "string"},
                    "expected_skill": {"type": "string"},
                },
                "required": ["id", "index", "text", "expected_skill"],
            },
        },
        "answer_matrix": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "question_id": {"type": "string"},
                    "answer_text": {"type": "string"},
                    "extraction_confidence": {"type": "number"},
                },
                "required": ["question_id", "answer_text", "extraction_confidence"],
            },
        },
        "extraction_confidence": {"type": "number"},
        "needs_review": {"type": "boolean"},
        "notes": {"type": "array", "items": {"type": "string"}},
    },
    "required": [
        "title",
        "subject",
        "class_name",
        "learning_objective",
        "student_display_name",
        "questions",
        "answer_matrix",
        "extraction_confidence",
        "needs_review",
        "notes",
    ],
}


def extract_pdf_text(path: Path) -> str:
    reader = PdfReader(str(path))
    pages = []
    for page in reader.pages:
        pages.append(page.extract_text() or "")
    return "\n".join(pages)


def extract_student_submission_from_pdf(
    path: Path,
    *,
    student_label: str,
    fallback_to_fixture: bool = True,
) -> dict[str, Any]:
    text = extract_pdf_text(path)

    openai_parsed = None
    openai_error = None
    if settings.OPENAI_API_KEY:
        try:
            openai_parsed = extract_with_openai(path, student_label=student_label)
        except Exception as exc:  # noqa: BLE001
            openai_error = str(exc)
            openai_parsed = None

    local_parsed = parse_student_submission_text(text, student_label=student_label)
    if openai_parsed is not None:
        parsed = openai_parsed
    elif local_parsed is not None:
        parsed = local_parsed
    elif fallback_to_fixture:
        parsed = fallback_submission(student_label)
    else:
        raise ValueError(f"Unable to parse submission from PDF: {path.name}")

    if openai_error:
        parsed["document"]["raw_extraction"]["openai_error"] = openai_error[:240]
        parsed["document"]["raw_extraction"]["fallback_reason"] = openai_error[:240]
    return parsed


def extract_with_openai(path: Path, *, student_label: str) -> dict[str, Any]:
    client = OpenAI(api_key=settings.OPENAI_API_KEY)
    with path.open("rb") as handle:
        uploaded = client.files.create(file=handle, purpose="user_data")
    response = client.responses.create(
        model=OPENAI_MODEL,
        temperature=0,
        max_output_tokens=1200,
        input=[
            {
                "role": "system",
                "content": [
                    {
                        "type": "input_text",
                        "text": (
                            "You extract one student's assessment from a PDF file. "
                            "Return only JSON with keys: title, subject, class_name, learning_objective, "
                            "student_display_name, questions, answer_matrix, extraction_confidence, needs_review, notes. "
                            "questions must be an array of objects with id, index, text, expected_skill. "
                            "answer_matrix must be an array of one student's answers with question_id, answer_text, extraction_confidence. "
                            "Use the provided student label if the document does not contain a student name."
                        ),
                    }
                ],
            },
            {
                "role": "user",
                "content": [
                    {
                        "type": "input_text",
                        "text": json.dumps(
                            {
                                "student_label": student_label,
                                "instruction": "Inspect the PDF file content and extract the student's answers.",
                            },
                            ensure_ascii=False,
                        ),
                    },
                    {
                        "type": "input_file",
                        "file_id": uploaded.id,
                    },
                ],
            },
        ],
        text={
            "format": {
                "type": "json_schema",
                "name": "student_submission",
                "strict": True,
                "schema": SUBMISSION_SCHEMA,
            }
        },
    )
    payload = response.output_text or "{}"
    return normalize_submission_json(
        json.loads(payload),
        student_label=student_label,
        source="openai_file",
        extra_raw={
            "file_id": uploaded.id,
            "file_name": uploaded.filename,
            "model": OPENAI_MODEL,
        },
    )


def parse_student_submission_text(text: str, *, student_label: str) -> dict[str, Any] | None:
    if not text.strip():
        return None
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    title = find_value(lines, "Titolo:", default="Verifica sulle frazioni")
    subject = find_value(lines, "Materia:", default="Matematica")
    class_name = find_value(lines, "Classe:", default="1A")
    objective = find_value(lines, "Obiettivo:", default="Comprendere le frazioni equivalenti")

    questions: list[dict[str, Any]] = []
    answers: list[dict[str, Any]] = []

    q_pattern = re.compile(r"^(\d+)[\)\.]\s*(.+)$")
    a_pattern = re.compile(r"^(?:Risposta\s*)?(\d+)[\)\.:]\s*(.+)$")
    current_question_id = None
    for line in lines:
        q_match = q_pattern.match(line)
        if q_match:
            index = int(q_match.group(1))
            question_text = q_match.group(2).strip()
            question_id = f"q{index}"
            if not any(item["id"] == question_id for item in questions):
                questions.append(
                    {
                        "id": question_id,
                        "index": index,
                        "text": question_text,
                        "expected_skill": "Da definire",
                    }
                )
            current_question_id = question_id
            continue

        a_match = a_pattern.match(line)
        if a_match:
            index = int(a_match.group(1))
            answer_text = a_match.group(2).strip()
            question_id = f"q{index}"
            answers.append(
                {
                    "student_id": "s1",
                    "question_id": question_id,
                    "answer_text": answer_text,
                    "extraction_confidence": 0.9,
                }
            )
            current_question_id = question_id
            continue

        if current_question_id and answers and answers[-1]["question_id"] == current_question_id:
            answers[-1]["answer_text"] = f"{answers[-1]['answer_text']} {line}".strip()

    if not questions or not answers:
        return None

    return normalize_submission_json(
        {
            "title": title,
            "subject": subject,
            "class_name": class_name,
            "learning_objective": objective,
            "student_display_name": student_label,
            "questions": questions,
            "answer_matrix": answers,
            "extraction_confidence": 0.86,
            "needs_review": False,
            "notes": ["parsed from PDF text"],
        },
        student_label=student_label,
        source="text",
    )


def normalize_submission_json(
    payload: dict[str, Any],
    *,
    student_label: str,
    source: str,
    extra_raw: dict[str, Any] | None = None,
) -> dict[str, Any]:
    questions = payload.get("questions") or []
    answers = payload.get("answer_matrix") or payload.get("answers") or []
    student_name = payload.get("student_display_name") or payload.get("student_name") or student_label
    title = payload.get("title") or "Verifica sulle frazioni"
    subject = payload.get("subject") or "Matematica"
    class_name = payload.get("class_name") or "1A"
    learning_objective = payload.get("learning_objective") or "Comprendere le frazioni equivalenti"

    normalized_questions = []
    for index, question in enumerate(questions, start=1):
        normalized_questions.append(
            {
                "id": question.get("id") or f"q{question.get('index', index)}",
                "index": int(question.get("index", index)),
                "text": question.get("text") or question.get("question") or "",
                "expected_skill": question.get("expected_skill") or "Da definire",
            }
        )

    question_lookup = {item["id"]: item for item in normalized_questions}
    normalized_answers = []
    for index, answer in enumerate(answers, start=1):
        question_id = answer.get("question_id") or f"q{answer.get('question_index', index)}"
        if question_id not in question_lookup:
            question_lookup[question_id] = {
                "id": question_id,
                "index": int(question_id[1:]) if question_id[1:].isdigit() else index,
                "text": "",
                "expected_skill": "Da definire",
            }
            normalized_questions.append(question_lookup[question_id])
        normalized_answers.append(
            {
                "student_id": "s1",
                "question_id": question_id,
                "answer_text": answer.get("answer_text") or answer.get("text") or "",
                "extraction_confidence": float(answer.get("extraction_confidence", payload.get("extraction_confidence", 0.84))),
            }
        )

    if not normalized_questions or not normalized_answers:
        raise ValueError("Empty submission after normalization")

    document = {
        "page_count": 1,
        "document_pages": [],
        "raw_extraction": {
            "source": source,
            "student_display_name": student_name,
            "title": title,
            "subject": subject,
            "class_name": class_name,
            **(extra_raw or {}),
        },
        "extraction_confidence": float(payload.get("extraction_confidence", 0.84)),
        "needs_review": bool(payload.get("needs_review", False)),
    }
    assessment = {
        "title": title,
        "subject": subject,
        "class_name": class_name,
        "learning_objective": learning_objective,
        "questions": normalized_questions,
        "students": [{"id": "s1", "display_name": student_name}],
        "answer_matrix": normalized_answers,
    }
    return {"document": document, "assessment": assessment, "summary": f"Parsed submission for {student_name} via {source}."}


def fallback_submission(student_label: str) -> dict[str, Any]:
    assessment = fixture_assessment()
    student_names = [student["display_name"] for student in assessment["students"]]
    student_name = student_label if student_label else student_names[0]
    student_index = 0
    if student_name in student_names:
        student_index = student_names.index(student_name)
    student = assessment["students"][student_index % len(assessment["students"])]
    answers = [item for item in assessment["answer_matrix"] if item["student_id"] == student["id"]]
    return {
        "document": {
            "page_count": 1,
            "document_pages": [],
            "raw_extraction": {"source": "fixture_fallback", "student_display_name": student["display_name"]},
            "extraction_confidence": 0.72,
            "needs_review": True,
        },
        "assessment": {
            "title": assessment["title"],
            "subject": assessment["subject"],
            "class_name": assessment["class_name"],
            "learning_objective": assessment["learning_objective"],
            "questions": assessment["questions"],
            "students": [{"id": "s1", "display_name": student["display_name"]}],
            "answer_matrix": [
                {
                    "student_id": "s1",
                    "question_id": item["question_id"],
                    "answer_text": item["answer_text"],
                    "extraction_confidence": item["extraction_confidence"],
                }
                for item in answers
            ],
        },
        "summary": f"Fixture fallback used for {student['display_name']}.",
    }


def find_value(lines: list[str], prefix: str, default: str = "") -> str:
    for line in lines:
        if line.startswith(prefix):
            return line.split(":", 1)[1].strip()
    return default
