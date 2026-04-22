"""Bucket selection + fallback + relaxed mode tests."""

from src.pipeline.hard_filter import Candidate
from src.pipeline.select import select


def _c(q: str, d: str) -> Candidate:
    c = Candidate(demo_question=q, demo_sql=f"SELECT {d}", difficulty_llm=d)
    c.difficulty_rule = d
    return c


def test_strict_full_2_2_2():
    cands = [
        _c("e1", "EASY"),
        _c("e2", "EASY"),
        _c("n1", "NON_NESTED"),
        _c("n2", "NON_NESTED"),
        _c("x1", "NESTED"),
        _c("x2", "NESTED"),
    ]
    r = select(cands)
    assert len(r.picks) == 3
    assert r.bucket_status == {"EASY": 1, "NON_NESTED": 1, "NESTED": 1}
    assert r.fallback_used is False


def test_strict_missing_nested_fallbacks_to_nonnested():
    cands = [_c("e1", "EASY"), _c("n1", "NON_NESTED"), _c("n2", "NON_NESTED")]
    r = select(cands)
    assert len(r.picks) == 3
    assert r.fallback_used is True
    # Missing NESTED -> pulled one NON_NESTED
    picked_diffs = [c.difficulty_rule for c in r.picks]
    assert picked_diffs.count("EASY") == 1
    assert picked_diffs.count("NON_NESTED") == 2
    assert picked_diffs.count("NESTED") == 0


def test_strict_missing_easy_fallbacks_to_nonnested():
    cands = [_c("n1", "NON_NESTED"), _c("n2", "NON_NESTED"), _c("x1", "NESTED")]
    r = select(cands)
    assert len(r.picks) == 3
    assert r.fallback_used is True
    picked_diffs = [c.difficulty_rule for c in r.picks]
    assert picked_diffs.count("NON_NESTED") == 2
    assert picked_diffs.count("NESTED") == 1
    assert picked_diffs.count("EASY") == 0


def test_strict_missing_nonnested_falls_back_to_nested_first():
    cands = [_c("e1", "EASY"), _c("x1", "NESTED"), _c("x2", "NESTED")]
    r = select(cands)
    assert len(r.picks) == 3
    assert r.fallback_used is True
    picked_diffs = [c.difficulty_rule for c in r.picks]
    assert picked_diffs.count("NESTED") == 2, "NESTED should donate before EASY"
    assert picked_diffs.count("EASY") == 1


def test_relaxed_takes_first_three_in_order():
    cands = [
        _c("e1", "EASY"),
        _c("e2", "EASY"),
        _c("n1", "NON_NESTED"),
        _c("x1", "NESTED"),
    ]
    r = select(cands, mode="relaxed")
    assert [c.demo_question for c in r.picks] == ["e1", "e2", "n1"]
    assert r.mode == "relaxed"
    assert r.fallback_used is False


def test_strict_vs_relaxed_differ():
    cands = [
        _c("e1", "EASY"),
        _c("e2", "EASY"),
        _c("n1", "NON_NESTED"),
        _c("x1", "NESTED"),
    ]
    strict_qs = [c.demo_question for c in select(cands).picks]
    relaxed_qs = [c.demo_question for c in select(cands, mode="relaxed").picks]
    assert set(strict_qs) == {"e1", "n1", "x1"}
    assert relaxed_qs == ["e1", "e2", "n1"]
    assert strict_qs != relaxed_qs
