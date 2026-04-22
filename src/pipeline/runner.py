"""End-to-end runner for all 5 methods (B0, B1, P1, A1, A2).

Usage:

    python -m src.pipeline.runner \\
        --method P1 \\
        --benchmark data/benchmark_final/benchmark_final_v1.jsonl \\
        --out-dir artifacts/runs/P1 \\
        --resume

Checkpoint contract:

- Predictions are appended to ``<out-dir>/<timestamp>/predictions.jsonl`` one
  record per question.
- ``--resume`` inspects the latest run directory (or a given ``--run-dir``)
  and skips questions whose ``id`` is already in predictions.
- A candidates cache is written to ``<run-dir>/candidates/<qid>.json`` so that
  A1 / A2 can reuse P1 candidates without another LLM call.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import yaml

from src.db import QueryTimeout, execute_with_timeout, get_schema_whitelist
from src.pipeline.final_sql import FinalSQLResult, run_final_sql
from src.pipeline.generate import generate_candidates
from src.pipeline.hard_filter import Candidate, hard_filter, parser_fail_safe
from src.pipeline.relabel_difficulty import DifficultyParseError, classify
from src.pipeline.select import SelectResult, select
from src.utils.config import load_protocol, project_root, resolve_path
from src.utils.jsonl import append_jsonl, load_done_ids, read_jsonl
from src.utils.logging import get_logger, setup_run_logger
from src.utils.seeding import seed_all

logger = get_logger(__name__)

METHODS = ("B0", "B1", "P1", "A1", "A2", "A3")


# ---------------------------------------------------------------------------
# Run setup
# ---------------------------------------------------------------------------


def _git_commit_hash() -> str | None:
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=project_root(), stderr=subprocess.DEVNULL
        )
        return out.decode("utf-8").strip()
    except Exception:
        return None


def _hash_file(p: Path) -> str:
    h = hashlib.sha256()
    h.update(p.read_bytes())
    return h.hexdigest()[:16]


def _prompt_hashes() -> dict[str, str]:
    prompts_dir = project_root() / "prompts"
    return {p.name: _hash_file(p) for p in sorted(prompts_dir.glob("*")) if p.is_file()}


def _new_run_dir(out_dir: Path) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    p = out_dir / stamp
    p.mkdir(parents=True, exist_ok=True)
    (p / "candidates").mkdir(exist_ok=True)
    return p


def _latest_run_dir(out_dir: Path) -> Path | None:
    if not out_dir.exists():
        return None
    candidates = [p for p in out_dir.iterdir() if p.is_dir()]
    if not candidates:
        return None
    candidates.sort()
    return candidates[-1]


def _write_run_config(run_dir: Path, method: str, args: argparse.Namespace) -> None:
    cfg = load_protocol()
    snapshot = {
        "run_id": run_dir.name,
        "method": method,
        "benchmark": str(args.benchmark),
        "protocol_version": cfg.get("version"),
        "protocol": cfg,
        "prompt_hashes": _prompt_hashes(),
        "git_commit": _git_commit_hash(),
        "args": vars(args),
        "started_at": datetime.now(timezone.utc).isoformat(),
    }
    (run_dir / "run_config.yaml").write_text(
        yaml.safe_dump(snapshot, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )


# ---------------------------------------------------------------------------
# Per-question record
# ---------------------------------------------------------------------------


@dataclass
class PredictionRecord:
    id: str
    question: str
    method: str
    gen_sql: str
    gen_error: str | None = None
    exec_ok: bool = False
    exec_error: str | None = None
    exec_rows_count: int | None = None
    latency_total_sec: float = 0.0
    latency_generate_sec: float | None = None
    latency_final_sql_sec: float | None = None
    tokens_in: int = 0
    tokens_out: int = 0
    llm_calls: int = 0
    response_ids: list[str] = field(default_factory=list)
    system_fingerprints: list[str] = field(default_factory=list)
    candidates_count: int | None = None
    candidates_passed_count: int | None = None
    bucket_status: dict[str, int] | None = None
    fallback_used: bool | None = None
    select_notes: list[str] = field(default_factory=list)
    filter_report_summary: list[dict[str, Any]] | None = None
    difficulty_agreement: dict[str, Any] | None = None
    extract_warning: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


# ---------------------------------------------------------------------------
# Method implementations
# ---------------------------------------------------------------------------


def _process_b0(question: str) -> tuple[FinalSQLResult | None, dict[str, Any]]:
    r = run_final_sql(question, examples=None, method="B0")
    info = {"examples": []}
    return r, info


def _load_fixed_demos() -> list[Candidate]:
    cfg = load_protocol()
    path = resolve_path(cfg["paths"]["fixed_demos"])
    if not path.exists():
        raise FileNotFoundError(
            f"Fixed demos not found at {path}. NB1 must produce fixed_demos_v1.jsonl first."
        )
    out: list[Candidate] = []
    for rec in read_jsonl(path):
        out.append(
            Candidate(
                demo_question=rec.get("question") or rec.get("demo_question", ""),
                demo_sql=rec.get("gold_sql") or rec.get("demo_sql", ""),
                difficulty_llm=None,
                difficulty_rule=rec.get("difficulty"),
                meta={"source": "fixed_demos_v1"},
            )
        )
    return out


def _process_b1(question: str, demos: list[Candidate]) -> tuple[FinalSQLResult | None, dict[str, Any]]:
    r = run_final_sql(question, examples=demos, method="B1")
    return r, {"examples": [c.demo_question for c in demos]}


def _relabel(cands: list[Candidate]) -> tuple[list[Candidate], dict[str, Any]]:
    """Attach difficulty_rule to each candidate; track agreement with LLM label."""
    matches = 0
    total = 0
    for c in cands:
        try:
            c.difficulty_rule = classify(c.demo_sql)
        except DifficultyParseError:
            c.difficulty_rule = None
        if c.difficulty_llm and c.difficulty_rule:
            total += 1
            if c.difficulty_llm == c.difficulty_rule:
                matches += 1
    agreement = matches / total if total else None
    return cands, {"n_with_both": total, "agreement": agreement}


def _candidates_cache_path(run_dir: Path, qid: str) -> Path:
    return run_dir / "candidates" / f"{qid}.json"


def _read_candidates_cache(path: Path) -> list[Candidate] | None:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    out: list[Candidate] = []
    for it in data.get("candidates", []):
        out.append(
            Candidate(
                demo_question=it["demo_question"],
                demo_sql=it["demo_sql"],
                difficulty_llm=it.get("difficulty_llm"),
                difficulty_rule=it.get("difficulty_rule"),
                meta=it.get("meta", {}),
            )
        )
    return out


def _write_candidates_cache(
    path: Path,
    *,
    cands: list[Candidate],
    target_question: str,
    gen_tokens: tuple[int, int],
    response_id: str | None,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "target_question": target_question,
        "response_id": response_id,
        "gen_tokens": {"in": gen_tokens[0], "out": gen_tokens[1]},
        "candidates": [
            {
                "demo_question": c.demo_question,
                "demo_sql": c.demo_sql,
                "difficulty_llm": c.difficulty_llm,
                "difficulty_rule": c.difficulty_rule,
                "meta": c.meta,
            }
            for c in cands
        ],
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _process_p1_family(
    question: str,
    *,
    method: str,
    schema: dict[str, set[str]],
    candidates_cache_dir: Path,
    reuse_cache: Path | None,
    qid: str,
    no_guardrails: bool = False,
) -> tuple[FinalSQLResult | None, dict[str, Any], PredictionRecord | None]:
    """Run the full (or ablated) pipeline for P1 / A1 / A2 / A3.

    If ``reuse_cache`` points to an existing candidates cache, we skip the
    generate stage entirely.
    """
    info: dict[str, Any] = {}
    t_gen0 = time.perf_counter()
    cands: list[Candidate] | None = None
    gen_in = gen_out = 0
    response_ids: list[str] = []
    fingerprints: list[str] = []

    if reuse_cache is not None:
        cands = _read_candidates_cache(reuse_cache)
        if cands:
            logger.info("qid=%s reusing %d cached candidates", qid, len(cands))
            info["candidates_source"] = "cache"
    if cands is None:
        gen = generate_candidates(question, no_guardrails=no_guardrails)
        cands = gen.candidates
        gen_in = gen.raw_response.prompt_tokens
        gen_out = gen.raw_response.completion_tokens
        if gen.raw_response.response_id:
            response_ids.append(gen.raw_response.response_id)
        if gen.raw_response.system_fingerprint:
            fingerprints.append(gen.raw_response.system_fingerprint)
        info["parse_retried"] = gen.parse_retried
        info["parse_errors"] = gen.parse_errors
        info["candidates_source"] = "generate"
    latency_gen = time.perf_counter() - t_gen0

    info["candidates_count"] = len(cands)

    # Apply filter stage (method-dependent)
    if method == "A1":
        passed, reports = parser_fail_safe(cands)
    else:  # P1 or A2 -> full hard filter
        passed, reports = hard_filter(cands, target_question=question, schema=schema)
    info["filter_passed_count"] = len(passed)
    info["filter_report_summary"] = [
        {"passed": r.passed, "reasons": r.reasons, "sql_preview": r.candidate.demo_sql[:120]}
        for r in reports
    ]

    # Relabel difficulty
    passed, agree = _relabel(passed)
    info["difficulty_agreement"] = agree

    # Cache candidates after relabel so A1/A2 can reuse (only when they came from generate)
    if info.get("candidates_source") == "generate":
        _write_candidates_cache(
            candidates_cache_dir / f"{qid}.json",
            cands=passed,  # store filtered+relabeled (pre-selection)
            target_question=question,
            gen_tokens=(gen_in, gen_out),
            response_id=response_ids[0] if response_ids else None,
        )

    # Select
    sel_mode = "relaxed" if method == "A2" else "strict"
    sel: SelectResult = select(passed, mode=sel_mode)
    info["bucket_status"] = sel.bucket_status
    info["fallback_used"] = sel.fallback_used
    info["select_notes"] = sel.notes

    if not sel.picks:
        info["select_empty"] = True
        return None, info, None  # caller marks as gen_error

    # Final SQL
    t_fs0 = time.perf_counter()
    fs = run_final_sql(question, examples=sel.picks, method=method, no_guardrails=no_guardrails)
    info["latency_final_sql_sec"] = time.perf_counter() - t_fs0
    info["latency_generate_sec"] = latency_gen
    info["tokens_in_generate"] = gen_in
    info["tokens_out_generate"] = gen_out
    if fs.raw_response.response_id:
        response_ids.append(fs.raw_response.response_id)
    if fs.raw_response.system_fingerprint:
        fingerprints.append(fs.raw_response.system_fingerprint)
    info["response_ids"] = response_ids
    info["system_fingerprints"] = fingerprints
    return fs, info, None


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------


def _execute_prediction(sql: str, timeout_sec: float) -> tuple[bool, str | None, int | None]:
    try:
        _cols, rows = execute_with_timeout(sql, timeout_sec=timeout_sec)
        return True, None, len(rows)
    except QueryTimeout as e:
        return False, f"timeout:{e}", None
    except Exception as e:
        return False, f"{type(e).__name__}:{e}", None


def _run_one(
    qrec: dict[str, Any],
    *,
    method: str,
    schema: dict[str, set[str]],
    fixed_demos: list[Candidate] | None,
    run_dir: Path,
    reuse_cache_root: Path | None,
    timeout_sec: float,
) -> PredictionRecord:
    qid = str(qrec.get("id") or qrec.get("question_id") or qrec.get("qid"))
    question = str(qrec.get("question") or qrec.get("nl"))
    rec = PredictionRecord(id=qid, question=question, method=method, gen_sql="")
    t0 = time.perf_counter()

    try:
        if method == "B0":
            fs, info = _process_b0(question)
        elif method == "B1":
            if not fixed_demos:
                raise RuntimeError("B1 requires fixed_demos_v1.jsonl")
            fs, info = _process_b1(question, fixed_demos)
        else:  # P1, A1, A2, A3
            reuse = None
            if reuse_cache_root is not None:
                cache_path = reuse_cache_root / f"{qid}.json"
                if cache_path.exists():
                    reuse = cache_path
            _no_guardrails = (method == "A3")
            fs, info, _maybe = _process_p1_family(
                question,
                method=method,
                schema=schema,
                candidates_cache_dir=run_dir / "candidates",
                reuse_cache=reuse,
                qid=qid,
                no_guardrails=_no_guardrails,
            )
            rec.candidates_count = info.get("candidates_count")
            rec.candidates_passed_count = info.get("filter_passed_count")
            rec.bucket_status = info.get("bucket_status")
            rec.fallback_used = info.get("fallback_used")
            rec.select_notes = info.get("select_notes", []) or []
            rec.filter_report_summary = info.get("filter_report_summary")
            rec.difficulty_agreement = info.get("difficulty_agreement")
            if info.get("latency_generate_sec") is not None:
                rec.latency_generate_sec = float(info["latency_generate_sec"])

        if fs is None:
            rec.gen_error = "empty_selection"
            return rec

        rec.gen_sql = fs.sql
        rec.extract_warning = fs.extract_warning
        rec.tokens_in += fs.raw_response.prompt_tokens
        rec.tokens_out += fs.raw_response.completion_tokens
        rec.llm_calls += 1 if method in ("B0", "B1") else 2
        if fs.raw_response.response_id:
            rec.response_ids.append(fs.raw_response.response_id)
        if fs.raw_response.system_fingerprint:
            rec.system_fingerprints.append(fs.raw_response.system_fingerprint)

        if method not in ("B0", "B1"):
            rec.tokens_in += int(info.get("tokens_in_generate", 0) or 0)
            rec.tokens_out += int(info.get("tokens_out_generate", 0) or 0)
            rec.latency_final_sql_sec = info.get("latency_final_sql_sec")

        ok, err, nrows = _execute_prediction(rec.gen_sql, timeout_sec)
        rec.exec_ok = ok
        rec.exec_error = err
        rec.exec_rows_count = nrows

    except Exception as e:
        rec.gen_error = f"{type(e).__name__}:{e}"
        logger.exception("qid=%s failed: %s", qid, e)
    finally:
        rec.latency_total_sec = time.perf_counter() - t0
    return rec


def _find_reuse_cache_root(out_runs_dir: Path, reuse_method: str) -> Path | None:
    p = out_runs_dir.parent / reuse_method
    latest = _latest_run_dir(p)
    if latest is None:
        return None
    cand = latest / "candidates"
    return cand if cand.exists() else None


def run(
    *,
    method: str,
    benchmark_path: Path,
    out_dir: Path,
    resume: bool,
    run_dir: Path | None,
    reuse_from: str | None,
    limit: int | None,
    timeout_sec: float | None,
) -> Path:
    """Orchestrate a full run. Returns the run directory path."""
    if method not in METHODS:
        raise ValueError(f"Unknown method {method!r}; expected one of {METHODS}")
    cfg = load_protocol()
    seed_all(int(cfg["sampling"]["seed"]))
    schema = get_schema_whitelist()
    timeout = float(timeout_sec) if timeout_sec else float(cfg["pipeline"]["exec_timeout_sec"])

    # Run dir (either resume into existing, or create new)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    if resume and run_dir is None:
        run_dir = _latest_run_dir(out_dir)
    if run_dir is None:
        run_dir = _new_run_dir(out_dir)
    setup_run_logger(f"runner.{method}", run_dir)
    logger.info("method=%s run_dir=%s benchmark=%s", method, run_dir, benchmark_path)

    # Persist run config (overwrites on resume — fine, same args expected)
    _write_run_config(run_dir, method, _args_namespace_for_config(benchmark_path, out_dir, method, resume, reuse_from))

    # Load benchmark
    benchmark = read_jsonl(benchmark_path)
    if limit:
        benchmark = benchmark[:limit]

    predictions_path = run_dir / "predictions.jsonl"
    done_ids = load_done_ids(predictions_path, id_key="id") if resume else set()
    if done_ids:
        logger.info("resume: %d predictions already present in %s", len(done_ids), predictions_path)

    fixed_demos = _load_fixed_demos() if method == "B1" else None
    reuse_cache_root: Path | None = None
    if reuse_from:
        reuse_cache_root = _find_reuse_cache_root(out_dir, reuse_from)
        if reuse_cache_root:
            logger.info("reusing candidates from %s", reuse_cache_root)

    n_total = len(benchmark)
    n_done_before = len(done_ids)
    n_processed = 0
    n_valid = 0
    n_error = 0
    t_start = time.perf_counter()

    # Header
    print(f"{'─' * 60}")
    print(f"  Method: {method} | Questions: {n_total} | Skipped: {n_done_before}")
    print(f"{'─' * 60}")

    for qrec in benchmark:
        qid = str(qrec.get("id") or qrec.get("question_id") or qrec.get("qid"))
        if qid in done_ids:
            continue
        rec = _run_one(
            qrec,
            method=method,
            schema=schema,
            fixed_demos=fixed_demos,
            run_dir=run_dir,
            reuse_cache_root=reuse_cache_root,
            timeout_sec=timeout,
        )
        append_jsonl(rec.as_dict(), predictions_path)
        n_processed += 1
        if rec.exec_ok:
            n_valid += 1
        elif rec.gen_error or rec.exec_error:
            n_error += 1

        # Progress display
        elapsed = time.perf_counter() - t_start
        avg_sec = elapsed / n_processed if n_processed else 0
        remaining = (n_total - n_done_before - n_processed) * avg_sec
        status = "✓" if rec.exec_ok else "✗"
        q_short = qrec.get("question", "")[:40]
        print(
            f"  [{n_processed:3d}/{n_total - n_done_before}] {qid:5s} {status} "
            f"{rec.latency_total_sec:5.1f}s | "
            f"valid={n_valid} err={n_error} | "
            f"ETA {remaining/60:.0f}m | {q_short}"
        )

    # Summary
    elapsed_total = time.perf_counter() - t_start
    print(f"{'─' * 60}")
    print(f"  ✅ {method} done: {n_processed} questions in {elapsed_total/60:.1f}min")
    print(f"     Valid SQL: {n_valid}/{n_processed} | Errors: {n_error}")
    print(f"     Run dir: {run_dir.name}")
    print(f"{'─' * 60}")

    # Aggregate summary
    _write_summary(run_dir, method)
    return run_dir


def _args_namespace_for_config(
    benchmark: Path, out_dir: Path, method: str, resume: bool, reuse_from: str | None
) -> argparse.Namespace:
    return argparse.Namespace(
        method=method,
        benchmark=str(benchmark),
        out_dir=str(out_dir),
        resume=resume,
        reuse_from=reuse_from,
    )


def _write_summary(run_dir: Path, method: str) -> None:
    preds_path = run_dir / "predictions.jsonl"
    if not preds_path.exists():
        return
    records = read_jsonl(preds_path)
    n = len(records)
    valid = sum(1 for r in records if r.get("exec_ok"))
    tot_in = sum(int(r.get("tokens_in") or 0) for r in records)
    tot_out = sum(int(r.get("tokens_out") or 0) for r in records)
    tot_calls = sum(int(r.get("llm_calls") or 0) for r in records)
    fallbacks = sum(1 for r in records if r.get("fallback_used"))
    summary = {
        "method": method,
        "run_dir": run_dir.name,
        "n_questions": n,
        "valid_sql_rate": valid / n if n else 0.0,
        "total_tokens_in": tot_in,
        "total_tokens_out": tot_out,
        "total_llm_calls": tot_calls,
        "fallback_used_count": fallbacks,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    (run_dir / "run_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Run a text-to-SQL method over a benchmark.")
    p.add_argument("--method", required=True, choices=list(METHODS))
    p.add_argument(
        "--benchmark",
        required=True,
        type=Path,
        help="Path to JSONL (each row: {id, question, gold_sql, difficulty?}).",
    )
    p.add_argument("--out-dir", required=True, type=Path)
    p.add_argument("--resume", action="store_true", help="Skip already-predicted ids.")
    p.add_argument(
        "--run-dir",
        type=Path,
        default=None,
        help="Force a specific existing run dir (default: latest under --out-dir when --resume).",
    )
    p.add_argument(
        "--reuse-from",
        choices=["P1", "B1", "B0", "A1", "A2"],
        default=None,
        help="Reuse candidates/*.json from this other method's latest run (A1/A2 reuse P1).",
    )
    p.add_argument("--limit", type=int, default=None)
    p.add_argument("--timeout-sec", type=float, default=None)
    return p


def main() -> None:
    args = _build_parser().parse_args()
    run_dir = run(
        method=args.method,
        benchmark_path=args.benchmark,
        out_dir=args.out_dir,
        resume=args.resume,
        run_dir=args.run_dir,
        reuse_from=args.reuse_from,
        limit=args.limit,
        timeout_sec=args.timeout_sec,
    )
    print(f"done. run_dir={run_dir}")


if __name__ == "__main__":
    main()
