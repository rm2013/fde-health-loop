"""Metrics for the ablation: agreement across repeats, confusion, and PPV."""

from __future__ import annotations

from typing import Dict, Iterable, List, Optional, Sequence, Tuple


def accuracy(pairs: Sequence[Tuple[str, str]]) -> Optional[float]:
    if not pairs:
        return None
    return sum(1 for gold, pred in pairs if gold == pred) / len(pairs)


def confusion(pairs: Sequence[Tuple[str, str]], labels: Iterable[str]) -> Dict[Tuple[str, str], int]:
    matrix: Dict[Tuple[str, str], int] = {}
    for gold, pred in pairs:
        matrix[(gold, pred)] = matrix.get((gold, pred), 0) + 1
    return matrix


def precision_for(matrix: Dict[Tuple[str, str], int], label: str) -> Optional[float]:
    predicted = sum(count for (gold, pred), count in matrix.items() if pred == label)
    if predicted == 0:
        return None
    correct = matrix.get((label, label), 0)
    return correct / predicted


def recall_for(matrix: Dict[Tuple[str, str], int], label: str) -> Optional[float]:
    actual = sum(count for (gold, pred), count in matrix.items() if gold == label)
    if actual == 0:
        return None
    return matrix.get((label, label), 0) / actual


def false_positive_rate(matrix: Dict[Tuple[str, str], int], label: str) -> Optional[float]:
    """Share of gold non-label cases that were predicted as label."""
    negatives = sum(count for (gold, pred), count in matrix.items() if gold != label)
    if negatives == 0:
        return None
    wrong = sum(count for (gold, pred), count in matrix.items() if gold != label and pred == label)
    return wrong / negatives


def cohen_kappa(first: Sequence[str], second: Sequence[str]) -> Optional[float]:
    if len(first) != len(second) or not first:
        return None
    labels = sorted(set(first) | set(second))
    observed = sum(1 for a, b in zip(first, second) if a == b) / len(first)
    expected = 0.0
    for label in labels:
        expected += (first.count(label) / len(first)) * (second.count(label) / len(second))
    if expected >= 1.0:
        return 1.0 if observed >= 1.0 else 0.0
    return (observed - expected) / (1 - expected)


def agreement(runs_per_case: Sequence[Sequence[str]]) -> Dict[str, Optional[float]]:
    """Run-to-run stability across repeats.

    runs_per_case is one list of labels per case, one entry per repeat. Percent
    agreement is computed within a case. Kappa is computed across cases: each
    repeat index acts as one rater over the case set, and we average pairwise
    Cohen kappa between repeat vectors. That answers "does the system say the same
    thing twice at dataset level", not "do two experts agree".

    A single case repeated three times cannot yield a meaningful kappa on its own,
    which is why kappa is a dataset-level statistic here.
    """
    rows = [list(runs) for runs in runs_per_case if len(runs) >= 2]
    if not rows:
        return {"unanimous_rate": None, "mean_pairwise_agreement": None, "mean_pairwise_kappa": None}

    repeats = min(len(row) for row in rows)
    rows = [row[:repeats] for row in rows]

    unanimous = [1.0 if len(set(row)) == 1 else 0.0 for row in rows]

    pairwise: List[float] = []
    for row in rows:
        case_pairs = [
            1.0 if row[i] == row[j] else 0.0
            for i in range(repeats)
            for j in range(i + 1, repeats)
        ]
        pairwise.append(sum(case_pairs) / len(case_pairs))

    kappas: List[float] = []
    for i in range(repeats):
        for j in range(i + 1, repeats):
            kappa = cohen_kappa([row[i] for row in rows], [row[j] for row in rows])
            if kappa is not None:
                kappas.append(kappa)

    return {
        "unanimous_rate": sum(unanimous) / len(unanimous),
        "mean_pairwise_agreement": sum(pairwise) / len(pairwise),
        "mean_pairwise_kappa": (sum(kappas) / len(kappas)) if kappas else None,
    }


def ppv_from_sens_spec(sensitivity: Optional[float], specificity: Optional[float], prevalence: float) -> Optional[float]:
    """Positive predictive value at a chosen prevalence."""
    if sensitivity is None or specificity is None:
        return None
    denominator = sensitivity * prevalence + (1 - specificity) * (1 - prevalence)
    if denominator <= 0:
        return None
    return (sensitivity * prevalence) / denominator
