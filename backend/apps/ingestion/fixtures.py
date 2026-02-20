from __future__ import annotations

from typing import Any


def fixture_assessment() -> dict[str, Any]:
    return {
        "title": "Verifica sulle frazioni",
        "subject": "Matematica",
        "class_name": "1A",
        "learning_objective": "Comprendere le frazioni equivalenti",
        "questions": [
            {"id": "q1", "index": 1, "text": "Che cos'è una frazione?", "expected_skill": "Definire una frazione come parte di un intero"},
            {"id": "q2", "index": 2, "text": "1/2 e 2/4 sono equivalenti? Spiega perché.", "expected_skill": "Riconoscere e spiegare equivalenza"},
            {"id": "q3", "index": 3, "text": "Quale frazione è maggiore tra 3/4 e 2/3? Spiega.", "expected_skill": "Confrontare frazioni"},
            {"id": "q4", "index": 4, "text": "Rappresenta 2/5 come parte di un intero.", "expected_skill": "Rappresentare una frazione"},
            {"id": "q5", "index": 5, "text": "In una pizza divisa in 8 fette, se ne mangi 4, che frazione hai mangiato? È uguale a 1/2?", "expected_skill": "Riconoscere equivalenza e parte di un intero"},
        ],
        "students": [
            {"id": "s1", "display_name": "Anna"},
            {"id": "s2", "display_name": "Bruno"},
            {"id": "s3", "display_name": "Chiara"},
            {"id": "s4", "display_name": "Diego"},
            {"id": "s5", "display_name": "Elena"},
        ],
        "answer_matrix": [
            {"student_id": "s1", "question_id": "q1", "answer_text": "È una parte di un intero diviso in parti uguali.", "extraction_confidence": 0.97},
            {"student_id": "s1", "question_id": "q2", "answer_text": "Sì, perché 1/2 e 2/4 hanno lo stesso valore: se semplifico 2/4 ottengo 1/2.", "extraction_confidence": 0.96},
            {"student_id": "s1", "question_id": "q3", "answer_text": "3/4 è maggiore perché ha denominatore uguale dopo il confronto con 2/3: 9/12 > 8/12.", "extraction_confidence": 0.95},
            {"student_id": "s1", "question_id": "q4", "answer_text": "Due parti colorate su cinque uguali.", "extraction_confidence": 0.95},
            {"student_id": "s1", "question_id": "q5", "answer_text": "Hai mangiato 4/8, che è uguale a 1/2.", "extraction_confidence": 0.97},
            {"student_id": "s2", "question_id": "q1", "answer_text": "Quando c'è un numero sopra e uno sotto.", "extraction_confidence": 0.92},
            {"student_id": "s2", "question_id": "q2", "answer_text": "Sì, perché 2 e 4 sono numeri doppi.", "extraction_confidence": 0.93},
            {"student_id": "s2", "question_id": "q3", "answer_text": "2/3 è maggiore perché 3 è più grande di 4? Non sono sicuro.", "extraction_confidence": 0.89},
            {"student_id": "s2", "question_id": "q4", "answer_text": "2 e 5 insieme.", "extraction_confidence": 0.91},
            {"student_id": "s2", "question_id": "q5", "answer_text": "4/8, sì perché 4 e 8 sono pari.", "extraction_confidence": 0.90},
            {"student_id": "s3", "question_id": "q1", "answer_text": "Una frazione indica quante parti prendi rispetto al totale.", "extraction_confidence": 0.96},
            {"student_id": "s3", "question_id": "q2", "answer_text": "Sì, perché sono equivalenti e rappresentano la stessa quantità.", "extraction_confidence": 0.95},
            {"student_id": "s3", "question_id": "q3", "answer_text": "3/4 è maggiore perché il numeratore è 3 e quindi c'è più pezzi presi.", "extraction_confidence": 0.91},
            {"student_id": "s3", "question_id": "q4", "answer_text": "Disegno un intero diviso in 5 parti e ne coloro 2.", "extraction_confidence": 0.96},
            {"student_id": "s3", "question_id": "q5", "answer_text": "4/8 sì, perché se divido per 4 ottengo 1/2.", "extraction_confidence": 0.95},
            {"student_id": "s4", "question_id": "q1", "answer_text": "È un numero con frazione e denominatore.", "extraction_confidence": 0.89},
            {"student_id": "s4", "question_id": "q2", "answer_text": "No, perché 2/4 è più grande di 1/2.", "extraction_confidence": 0.89},
            {"student_id": "s4", "question_id": "q3", "answer_text": "3/4 è maggiore perché 4 è più grande di 3.", "extraction_confidence": 0.90},
            {"student_id": "s4", "question_id": "q4", "answer_text": "Metto 2 sopra e 5 sotto.", "extraction_confidence": 0.90},
            {"student_id": "s4", "question_id": "q5", "answer_text": "Hai mangiato 4/8 ma non so se è uguale a 1/2.", "extraction_confidence": 0.88},
            {"student_id": "s5", "question_id": "q1", "answer_text": "Una parte di un tutto.", "extraction_confidence": 0.95},
            {"student_id": "s5", "question_id": "q2", "answer_text": "Sì, 2/4 e 1/2 sono uguali perché rappresentano metà.", "extraction_confidence": 0.96},
            {"student_id": "s5", "question_id": "q3", "answer_text": "3/4 è maggiore perché confrontando i quarti con i terzi si vede che i quarti sono più piccoli come pezzi.", "extraction_confidence": 0.94},
            {"student_id": "s5", "question_id": "q4", "answer_text": "Coloro 2 parti su 5.", "extraction_confidence": 0.95},
            {"student_id": "s5", "question_id": "q5", "answer_text": "Sì, 4/8 è uguale a 1/2.", "extraction_confidence": 0.97},
        ],
    }

