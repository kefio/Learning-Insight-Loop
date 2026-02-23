"""
Class Understanding Score — Modular scoring service.

Computes a pedagogically meaningful 0–100 score representing the overall level
of understanding of the class, combining accuracy, reasoning quality, and stability.

Formula
--------
score = 0.45 * accuracy_score + 0.35 * reasoning_quality_score + 0.20 * stability_score

Components
-----------
- accuracy_score:     average mapped correctness over ALL answers (0–100)
- reasoning_quality: average mapped reasoning type over ALL answers (0–100)
- stability_score:    cluster-weighted average from final student profiles (0–100)

Labels
------
- 0–39  → Fragile
- 40–59  → Parziale
- 60–79  → In consolidamento
- 80–100 → Solida
"""

from __future__ import annotations

from typing import Any


CORRECTNESS_MAP: dict[str, float] = {
    "correct": 1.0,
    "partial": 0.5,
    "unclear": 0.5,
    "incorrect": 0.0,
}

REASONING_MAP: dict[str, float] = {
    "correct reasoning": 1.0,
    "superficial": 0.7,
    "confused / incomplete": 0.4,
    "uncertain": 0.4,
    "guessing": 0.4,
    "misconception": 0.0,
}

CLUSTER_MAP: dict[str, float] = {
    "strong": 1.0,
    "superficial": 0.7,
    "confused": 0.4,
    "misconception": 0.1,
}

LABEL_THRESHOLDS: list[tuple[int, str]] = [
    (80, "Solida"),
    (60, "In consolidamento"),
    (40, "Parziale"),
    (0, "Fragile"),
]

WEIGHTS = {"accuracy": 0.45, "reasoning_quality": 0.35, "stability": 0.20}


def normalize_correctness(correctness: str | None) -> float:
    """Map a correctness label to its numeric value (0–1)."""
    if not correctness:
        return 0.0
    return CORRECTNESS_MAP.get(correctness.lower().strip(), 0.0)


def normalize_reasoning(reasoning_type: str | None) -> float:
    """Map a reasoning type label to its numeric value (0–1)."""
    if not reasoning_type:
        return 0.0
    return REASONING_MAP.get(reasoning_type.lower().strip(), 0.0)


def normalize_cluster(cluster_key: str | None) -> float:
    """Map a student cluster key to its numeric value (0–1)."""
    if not cluster_key:
        return 0.0
    return CLUSTER_MAP.get(cluster_key.lower().strip(), 0.0)


def compute_accuracy_score(evaluations: list[dict[str, Any]]) -> float:
    """
    Compute accuracy score (0–100) from all answer evaluations.

    Maps each answer's correctness to a numeric value, averages them, and returns
    the result on a 0–100 scale.
    """
    if not evaluations:
        return 0.0
    total = sum(normalize_correctness(e.get("correctness")) for e in evaluations)
    return round((total / len(evaluations)) * 100)


def compute_reasoning_quality_score(evaluations: list[dict[str, Any]]) -> float:
    """
    Compute reasoning quality score (0–100) from all answer evaluations.

    Maps each answer's reasoning_type to a numeric value, averages them, and returns
    the result on a 0–100 scale.
    """
    if not evaluations:
        return 0.0
    total = sum(normalize_reasoning(e.get("reasoning_type")) for e in evaluations)
    return round((total / len(evaluations)) * 100)


def compute_stability_score(student_profiles: list[dict[str, Any]]) -> float:
    """
    Compute stability score (0–100) from final student cluster distribution.

    Uses each student's assigned group/cluster (from the diagnostic pipeline) as a
    weight. Returns the weighted average on a 0–100 scale.
    """
    if not student_profiles:
        return 0.0

    total_students = len(student_profiles)
    weighted_sum = sum(
        normalize_cluster(p.get("group") or p.get("reasoning_profile"))
        for p in student_profiles
    )
    return round((weighted_sum / total_students) * 100)


def derive_label(score: int) -> str:
    """Derive the class understanding label from a numeric score."""
    for threshold, label in LABEL_THRESHOLDS:
        if score >= threshold:
            return label
    return "Fragile"


def compute_class_understanding_score(
    evaluations: list[dict[str, Any]],
    student_profiles: list[dict[str, Any]],
    *,
    include_subcomponents: bool = True,
) -> dict[str, Any]:
    """
    Compute the full class understanding score and label.

    Parameters
    ----------
    evaluations:      List of answer evaluation dicts from the diagnostic pipeline.
    student_profiles: List of student profile dicts with 'group' or 'reasoning_profile' keys.
    include_subcomponents: If True, include intermediate scores in the output.

    Returns
    -------
    A dict containing:
      - class_understanding_score (int, 0–100)
      - class_understanding_label (str)
      - accuracy_score (float, only if include_subcomponents)
      - reasoning_quality_score (float, only if include_subcomponents)
      - stability_score (float, only if include_subcomponents)
    """
    accuracy = compute_accuracy_score(evaluations)
    reasoning = compute_reasoning_quality_score(evaluations)
    stability = compute_stability_score(student_profiles)

    raw_score = (
        WEIGHTS["accuracy"] * accuracy
        + WEIGHTS["reasoning_quality"] * reasoning
        + WEIGHTS["stability"] * stability
    )
    score = max(0, min(100, int(round(raw_score))))
    label = derive_label(score)

    result: dict[str, Any] = {
        "class_understanding_score": score,
        "class_understanding_label": label,
    }

    if include_subcomponents:
        result["accuracy_score"] = accuracy
        result["reasoning_quality_score"] = reasoning
        result["stability_score"] = stability

    return result