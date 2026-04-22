"""Head-to-head comparison between two methods.

Per the plan (v5), v1 keeps statistics minimal: only paired head-to-head
counts (A wins, B wins, both correct, both wrong). No McNemar test, no
bootstrap, no p-values — with n=100 and a single focal pair (B1 vs P1),
raw win/loss counts are enough to support the claim.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from src.eval.metrics import PerQuestion


@dataclass
class HeadToHead:
    method_a: str
    method_b: str
    both_correct: int
    a_only: int
    b_only: int
    both_wrong: int

    @property
    def n(self) -> int:
        return self.both_correct + self.a_only + self.b_only + self.both_wrong

    def as_dict(self) -> dict[str, Any]:
        return {
            "method_a": self.method_a,
            "method_b": self.method_b,
            "n": self.n,
            "both_correct": self.both_correct,
            "a_only_correct": self.a_only,
            "b_only_correct": self.b_only,
            "both_wrong": self.both_wrong,
        }


def head_to_head(
    per_q_a: list[PerQuestion],
    per_q_b: list[PerQuestion],
    *,
    method_a: str,
    method_b: str,
) -> HeadToHead:
    a_map = {p.id: p for p in per_q_a}
    b_map = {p.id: p for p in per_q_b}
    common_ids = sorted(set(a_map.keys()) & set(b_map.keys()))
    both_correct = a_only = b_only = both_wrong = 0
    for qid in common_ids:
        ca = a_map[qid].correct
        cb = b_map[qid].correct
        if ca and cb:
            both_correct += 1
        elif ca and not cb:
            a_only += 1
        elif cb and not ca:
            b_only += 1
        else:
            both_wrong += 1
    return HeadToHead(
        method_a=method_a,
        method_b=method_b,
        both_correct=both_correct,
        a_only=a_only,
        b_only=b_only,
        both_wrong=both_wrong,
    )


__all__ = [
    "HeadToHead",
    "head_to_head",
]
