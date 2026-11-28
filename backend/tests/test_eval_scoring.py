import json
from collections import Counter
from pathlib import Path

import pytest
from eval_scoring import LABELS, score

FIXTURE = Path(__file__).resolve().parent.parent.parent / "fixtures" / "eval" / "claim_pairs.json"


def test_perfect_predictions():
    g = {"a": "SUPPORTS", "b": "CONTRADICTS", "c": "NONE"}
    r = score(g, dict(g))
    assert r["accuracy"] == 1.0
    assert r["false_contradictions"] == 0
    assert r["per_label"]["CONTRADICTS"]["precision"] == 1.0


def test_false_contradiction_counted():
    g = {"a": "RELATED", "b": "CONTRADICTS", "c": "NONE"}
    p = {"a": "CONTRADICTS", "b": "CONTRADICTS", "c": "CONTRADICTS"}
    r = score(g, p)
    assert r["false_contradictions"] == 2
    assert r["false_contradiction_ids"] == ["a", "c"]
    assert r["per_label"]["CONTRADICTS"]["precision"] == pytest.approx(1 / 3)
    assert r["per_label"]["CONTRADICTS"]["recall"] == 1.0


def test_missed_contradiction_is_not_false_contradiction():
    r = score({"a": "CONTRADICTS"}, {"a": "RELATED"})
    assert r["false_contradictions"] == 0
    assert r["per_label"]["CONTRADICTS"]["recall"] == 0.0
    assert r["per_label"]["CONTRADICTS"]["precision"] is None


def test_missing_prediction_counts_wrong():
    r = score({"a": "SUPPORTS", "b": "NONE"}, {"a": "SUPPORTS"})
    assert r["accuracy"] == 0.5


def test_bad_labels_and_ids_rejected():
    with pytest.raises(ValueError):
        score({"a": "SUPPORTS"}, {"a": "MAYBE"})
    with pytest.raises(ValueError):
        score({"a": "SUPPORTS"}, {"zzz": "SUPPORTS"})


def test_empty():
    assert score({}, {})["accuracy"] is None


def test_fixture_is_well_formed():
    doc = json.loads(FIXTURE.read_text(encoding="utf-8"))
    pairs = doc["pairs"]
    assert 20 <= len(pairs) <= 30
    assert len({p["id"] for p in pairs}) == len(pairs)
    for p in pairs:
        assert p["gold"] in LABELS
        assert p["claim_a"] and p["claim_b"] and p["note"]
    counts = Counter(p["gold"] for p in pairs)
    assert all(counts[lab] >= 4 for lab in LABELS)
    assert "synthetic" in doc["_synthetic"].lower()
    assert "not been reviewed" in doc["_gold_note"].lower() or "not" in doc["_gold_note"].lower()
