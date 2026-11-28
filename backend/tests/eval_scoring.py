"""Pure scoring for the claim-pair eval set (fixtures/eval/claim_pairs.json).

No model is called here: callers pass predicted labels, we compare them to gold.
The headline number is false_contradictions (CLAUDE.md rule 5): wrongly calling a
pair a contradiction is worse than missing one.
"""
from __future__ import annotations

LABELS: tuple[str, ...] = ("SUPPORTS", "CONTRADICTS", "RELATED", "NONE")


def score(gold: dict[str, str], predicted: dict[str, str]) -> dict:
    """Score predictions keyed by pair id.

    A pair missing from `predicted` counts as wrong, so a crash on one pair
    cannot silently inflate accuracy. Unknown labels or ids raise ValueError.
    """
    for name, d in (("gold", gold), ("predicted", predicted)):
        for k, v in d.items():
            if v not in LABELS:
                raise ValueError(f"unknown {name} label {v!r} for {k}")
    unknown_ids = set(predicted) - set(gold)
    if unknown_ids:
        raise ValueError(f"predictions for unknown ids: {sorted(unknown_ids)}")

    total = len(gold)
    correct = sum(1 for k, g in gold.items() if predicted.get(k) == g)
    per_label = {}
    for lab in LABELS:
        tp = sum(1 for k, g in gold.items() if g == lab and predicted.get(k) == lab)
        pred_n = sum(1 for k in gold if predicted.get(k) == lab)
        gold_n = sum(1 for g in gold.values() if g == lab)
        per_label[lab] = {
            "precision": tp / pred_n if pred_n else None,
            "recall": tp / gold_n if gold_n else None,
            "support": gold_n,
        }
    false_contra = sorted(
        k for k, g in gold.items() if g != "CONTRADICTS" and predicted.get(k) == "CONTRADICTS"
    )
    return {
        "total": total,
        "correct": correct,
        "accuracy": correct / total if total else None,
        "per_label": per_label,
        "false_contradictions": len(false_contra),
        "false_contradiction_ids": false_contra,
    }
