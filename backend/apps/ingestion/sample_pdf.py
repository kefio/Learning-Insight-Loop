from __future__ import annotations

from io import BytesIO
from typing import Any

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from apps.ingestion.fixtures import fixture_assessment


def generate_sample_pdf_bytes_for_student(student_name: str) -> bytes:
    assessment = fixture_assessment()
    student = next((item for item in assessment["students"] if item["display_name"] == student_name), assessment["students"][0])
    answers = [item for item in assessment["answer_matrix"] if item["student_id"] == student["id"]]
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4
    y = height - 48

    lines = [
        f"Titolo: {assessment['title']}",
        f"Materia: {assessment['subject']}",
        f"Classe: {assessment['class_name']}",
        f"Obiettivo: {assessment['learning_objective']}",
        f"Studente: {student['display_name']}",
        "",
        "Domande e risposte:",
    ]
    for question in assessment["questions"]:
        answer = next(item["answer_text"] for item in answers if item["question_id"] == question["id"])
        lines.append(f"{question['index']}) {question['text']}")
        lines.append(f"Risposta {question['index']}: {answer}")
        lines.append("")

    pdf.setFont("Helvetica-Bold", 14)
    pdf.drawString(48, y, "Learning Insight Loop")
    y -= 20
    pdf.setFont("Helvetica", 10)
    for line in lines:
        if y < 56:
            pdf.showPage()
            y = height - 48
            pdf.setFont("Helvetica", 10)
        pdf.drawString(48, y, line)
        y -= 14

    pdf.save()
    return buffer.getvalue()


def generate_sample_pdf_bytes() -> bytes:
    return generate_sample_pdf_bytes_for_student("Anna")

