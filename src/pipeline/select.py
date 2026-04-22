"""STAGE 4: Selection — bucket 1-1-1 with deterministic fallback.

Input: list of candidates that have ALREADY been labeled with `difficulty_rule`
via :mod:`src.pipeline.relabel_difficulty`.

Output: up to 3 candidates, one per difficulty bucket (strict mode) or the
first 3 pass-filter candidates in generation order (relaxed mode, for A2).

Fallback rules when a bucket is empty (strict mode):

- missing NESTED     -> take an extra NON_NESTED (if any), else extra EASY
- missing EASY       -> take an extra NON_NESTED (if any), else extra NESTED
- missing NON_NESTED -> take either remaining bucket (prefer NESTED over EASY)

Fallback is applied **in a deterministic order** to keep the method reproducible.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Literal

from src.pipeline.hard_filter import Candidate

SelectMode = Literal["strict", "relaxed"]


@dataclass
class SelectResult:
    picks: list[Candidate]
    bucket_status: dict[str, int]  # e.g. {"EASY": 1, "NON_NESTED": 1, "NESTED": 1}
    fallback_used: bool
    mode: SelectMode
    notes: list[str]


_ORDER = ("EASY", "NON_NESTED", "NESTED")


def select(
    candidates: Iterable[Candidate],
    *,
    mode: SelectMode = "strict",
    target_per_bucket: int = 1,
) -> SelectResult:
    """Choose demos from filtered+labeled candidates.

    In **strict** mode: try to pick exactly `target_per_bucket` from each of
    {EASY, NON_NESTED, NESTED}. If a bucket is short, backfill from adjacent
    buckets in a fixed order (NON_NESTED first as it's the "middle" bucket).

    In **relaxed** mode: return the first `3 * target_per_bucket` candidates
    in the order given (i.e. generation order), ignoring bucket constraints.
    """
    cands = list(candidates)
    notes: list[str] = []
    if mode == "relaxed":
        n = 3 * target_per_bucket
        picks = cands[:n]
        status = {b: sum(1 for c in picks if c.difficulty_rule == b) for b in _ORDER}
        return SelectResult(
            picks=picks,
            bucket_status=status,
            fallback_used=False,
            mode="relaxed",
            notes=["relaxed mode: took first N pass-filter in generation order"],
        )

    # strict mode
    buckets: dict[str, list[Candidate]] = {b: [] for b in _ORDER}
    for c in cands:
        b = c.difficulty_rule or "EASY"
        if b not in buckets:
            b = "EASY"
        buckets[b].append(c)

    picks: list[Candidate] = []
    used_ids: set[int] = set()
    fallback = False

    # Primary pick: one per bucket
    for b in _ORDER:
        if buckets[b]:
            picks.append(buckets[b][0])
            used_ids.add(id(buckets[b][0]))

    # Fill missing buckets deterministically
    needed = {b: max(0, target_per_bucket - sum(1 for p in picks if p.difficulty_rule == b)) for b in _ORDER}
    for miss in _ORDER:
        while needed[miss] > 0:
            donor = _fallback_donor(miss, buckets, used_ids)
            if donor is None:
                notes.append(f"could_not_fill_bucket:{miss}")
                break
            picks.append(donor)
            used_ids.add(id(donor))
            needed[miss] -= 1
            fallback = True
            notes.append(f"fallback:{miss}_filled_from_{donor.difficulty_rule}")

    status = {b: sum(1 for c in picks if c.difficulty_rule == b) for b in _ORDER}
    return SelectResult(
        picks=picks,
        bucket_status=status,
        fallback_used=fallback,
        mode="strict",
        notes=notes,
    )


def _fallback_donor(
    missing: str,
    buckets: dict[str, list[Candidate]],
    used_ids: set[int],
) -> Candidate | None:
    """Deterministic fallback ordering per the rubric."""
    if missing == "NESTED":
        order = ("NON_NESTED", "EASY")
    elif missing == "EASY":
        order = ("NON_NESTED", "NESTED")
    else:  # missing NON_NESTED
        order = ("NESTED", "EASY")
    for donor_bucket in order:
        for c in buckets[donor_bucket]:
            if id(c) not in used_ids:
                return c
    return None


__all__ = ["SelectMode", "SelectResult", "select"]
