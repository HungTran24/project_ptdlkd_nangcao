"""Evaluation metrics: EX, Valid-SQL rate, EX per difficulty.

Takes a benchmark (with `gold_sql` and optional `difficulty`) and a predictions
JSONL file, re-executes both gold and predicted SQL against the DB, and reports:

- Execution Accuracy (overall).
- Valid SQL rate (predicted SQL executes without error).
- Execution Accuracy per difficulty bucket.

Uses `src.db.compare_result_sets` for order-insensitive multiset comparison by
default (order-sensitive only when gold has top-level ORDER BY).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from src.db import (
    QueryTimeout,
    compare_result_sets,
    execute_with_timeout,
    gold_is_order_sensitive,
)
from src.utils.config import load_protocol
from src.utils.jsonl import read_jsonl


@dataclass
class PerQuestion:
    id: str
    question: str
    difficulty: str | None
    gold_sql: str
    pred_sql: str
    pred_valid: bool
    pred_exec_error: str | None
    gold_exec_error: str | None
    correct: bool
    notes: list[str] = field(default_factory=list)


@dataclass
class MetricsResult:
    method: str
    n_total: int
    n_valid: int
    n_correct: int
    per_question: list[PerQuestion]

    @property
    def valid_rate(self) -> float:
        return self.n_valid / self.n_total if self.n_total else 0.0

    @property
    def ex(self) -> float:
        return self.n_correct / self.n_total if self.n_total else 0.0

    def ex_by_difficulty(self) -> dict[str, dict[str, float | int]]:
        out: dict[str, dict[str, float | int]] = {}
        buckets: dict[str, list[PerQuestion]] = {}
        for pq in self.per_question:
            key = pq.difficulty or "UNKNOWN"
            buckets.setdefault(key, []).append(pq)
        for k, lst in buckets.items():
            n = len(lst)
            c = sum(1 for p in lst if p.correct)
            out[k] = {"n": n, "correct": c, "ex": c / n if n else 0.0}
        return out


def evaluate_predictions(
    benchmark_path: str | Path,
    predictions_path: str | Path,
    *,
    method: str,
    timeout_sec: float | None = None,
) -> MetricsResult:
    """Re-execute gold + predicted SQL and compute EX metrics."""
    cfg = load_protocol()
    if timeout_sec is None:
        timeout_sec = float(cfg["pipeline"]["exec_timeout_sec"])
    gold_records = {str(r.get("id") or r.get("qid")): r for r in read_jsonl(benchmark_path)}
    pred_records = {str(r.get("id")): r for r in read_jsonl(predictions_path)}

    per_q: list[PerQuestion] = []
    for qid, gold in gold_records.items():
        pred = pred_records.get(qid)
        if pred is None:
            per_q.append(
                PerQuestion(
                    id=qid,
                    question=str(gold.get("question", "")),
                    difficulty=gold.get("difficulty"),
                    gold_sql=str(gold.get("gold_sql", "")),
                    pred_sql="",
                    pred_valid=False,
                    pred_exec_error="no_prediction",
                    gold_exec_error=None,
                    correct=False,
                )
            )
            continue

        gold_sql = str(gold.get("gold_sql", ""))
        pred_sql = str(pred.get("gen_sql", ""))

        gold_err: str | None = None
        pred_err: str | None = None
        correct = False
        valid = False

        try:
            _g_cols, gold_rows = execute_with_timeout(gold_sql, timeout_sec=timeout_sec)
        except QueryTimeout:
            gold_err = "timeout"
            gold_rows = []
        except Exception as e:
            gold_err = f"{type(e).__name__}:{e}"
            gold_rows = []

        try:
            _p_cols, pred_rows = execute_with_timeout(pred_sql, timeout_sec=timeout_sec)
            valid = True
        except QueryTimeout:
            pred_err = "timeout"
            pred_rows = []
        except Exception as e:
            pred_err = f"{type(e).__name__}:{e}"
            pred_rows = []

        if valid and gold_err is None:
            order_sensitive = gold_is_order_sensitive(gold_sql)
            correct = compare_result_sets(pred_rows, gold_rows, order_sensitive=order_sensitive)

        per_q.append(
            PerQuestion(
                id=qid,
                question=str(gold.get("question", "")),
                difficulty=gold.get("difficulty"),
                gold_sql=gold_sql,
                pred_sql=pred_sql,
                pred_valid=valid,
                pred_exec_error=pred_err,
                gold_exec_error=gold_err,
                correct=correct,
            )
        )

    return MetricsResult(
        method=method,
        n_total=len(per_q),
        n_valid=sum(1 for p in per_q if p.pred_valid),
        n_correct=sum(1 for p in per_q if p.correct),
        per_question=per_q,
    )


def summary_dict(res: MetricsResult) -> dict[str, Any]:
    return {
        "method": res.method,
        "n_total": res.n_total,
        "ex": res.ex,
        "valid_sql_rate": res.valid_rate,
        "n_correct": res.n_correct,
        "n_valid": res.n_valid,
        "ex_by_difficulty": res.ex_by_difficulty(),
    }


__all__ = ["MetricsResult", "PerQuestion", "evaluate_predictions", "summary_dict"]
