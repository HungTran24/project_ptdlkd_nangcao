"""Integration-style tests for triage pack building."""

from __future__ import annotations

import json
import shutil
import sys
import uuid
from pathlib import Path

import pytest

from src.db import default_db_path
from src.triage.build_pack import main as build_pack_main
from src.triage.core import build_pack
from src.triage.manifest import load_manifest
from src.triage.summarize import main as summarize_main
from src.utils.jsonl import write_jsonl


pytestmark = pytest.mark.skipif(
    not default_db_path().exists(),
    reason=f"SQLite DB not found at {default_db_path()}",
)


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


@pytest.fixture
def workspace_tmp() -> Path:
    base = Path.cwd() / "scratch" / "pytest_triage_build" / uuid.uuid4().hex
    base.mkdir(parents=True, exist_ok=True)
    try:
        yield base
    finally:
        shutil.rmtree(base, ignore_errors=True)


def _make_manifest(tmp_path: Path) -> Path:
    benchmark = [
        {
            "id": "Q1",
            "question": "Có bao nhiêu department khác nhau?",
            "gold_sql": "SELECT COUNT(DISTINCT department_name) AS n_departments FROM products",
            "difficulty": "EASY",
            "sql_pattern": "COUNT_DISTINCT",
        },
        {
            "id": "Q2",
            "question": "Ngày đặt hàng gần nhất?",
            "gold_sql": "SELECT MAX(order_date) AS latest_order_date FROM orders",
            "difficulty": "EASY",
            "sql_pattern": "AGG",
        },
        {
            "id": "Q3",
            "question": "Department nào có nhiều sản phẩm nhất?",
            "gold_sql": (
                "SELECT department_name, COUNT(*) AS n_products "
                "FROM products GROUP BY department_name ORDER BY n_products DESC LIMIT 1"
            ),
            "difficulty": "NON_NESTED",
            "sql_pattern": "GROUP_LIMIT",
        },
        {
            "id": "Q4",
            "question": "Tong so luot access log trong he thong?",
            "gold_sql": "SELECT COUNT(*) AS total_access_logs FROM access_logs",
            "difficulty": "EASY",
        },
    ]
    benchmark_path = tmp_path / "benchmark.jsonl"
    write_jsonl(benchmark, benchmark_path)

    b1_run = tmp_path / "runs" / "B1"
    p1_run = tmp_path / "runs" / "P1"
    b1_records = [
        {"id": "Q1", "question": benchmark[0]["question"], "gen_sql": benchmark[0]["gold_sql"], "extract_warning": None},
        {"id": "Q2", "question": benchmark[1]["question"], "gen_sql": "SELECT MIN(order_date) AS earliest_order_date FROM orders", "extract_warning": None},
        {"id": "Q3", "question": benchmark[2]["question"], "gen_sql": "SELECT department_name, COUNT(*) AS n_products FROM products GROUP BY department_name", "extract_warning": None},
        {"id": "Q4", "question": benchmark[3]["question"], "gen_sql": benchmark[3]["gold_sql"], "extract_warning": None},
    ]
    p1_records = [
        {
            "id": "Q1",
            "question": benchmark[0]["question"],
            "gen_sql": "SELECT COUNT(*) AS n_departments FROM products",
            "extract_warning": None,
            "filter_report_summary": [
                {"passed": True, "reasons": [], "sql_preview": "SELECT product_name FROM products"},
                {"passed": False, "reasons": ["c_exec_error"], "sql_preview": "SELECT broken FROM products"},
            ],
            "bucket_status": {"EASY": 1, "NON_NESTED": 1, "NESTED": 1},
            "fallback_used": False,
            "candidates_count": 3,
            "candidates_passed_count": 3,
        },
        {
            "id": "Q2",
            "question": benchmark[1]["question"],
            "gen_sql": benchmark[1]["gold_sql"],
            "extract_warning": "no_fenced_sql_block_used_head_scan",
            "filter_report_summary": None,
            "bucket_status": {"EASY": 1, "NON_NESTED": 1, "NESTED": 1},
            "fallback_used": False,
            "candidates_count": 3,
            "candidates_passed_count": 3,
        },
        {
            "id": "Q3",
            "question": benchmark[2]["question"],
            "gen_sql": "SELECT department_name FROM products",
            "extract_warning": None,
            "filter_report_summary": None,
            "bucket_status": {"EASY": 1, "NON_NESTED": 1, "NESTED": 1},
            "fallback_used": False,
            "candidates_count": 3,
            "candidates_passed_count": 3,
        },
        {
            "id": "Q4",
            "question": benchmark[3]["question"],
            "gen_sql": benchmark[3]["gold_sql"],
            "extract_warning": None,
            "filter_report_summary": None,
            "bucket_status": {"EASY": 1, "NON_NESTED": 1, "NESTED": 1},
            "fallback_used": False,
            "candidates_count": 3,
            "candidates_passed_count": 3,
        },
    ]
    write_jsonl(b1_records, b1_run / "predictions.jsonl")
    write_jsonl(p1_records, p1_run / "predictions.jsonl")

    _write_json(
        p1_run / "candidates" / "Q1.json",
        {
            "candidates": [
                {
                    "demo_question": "Q easy",
                    "demo_sql": "SELECT COUNT(*) FROM products",
                    "difficulty_llm": "EASY",
                    "difficulty_rule": "EASY",
                    "meta": {},
                },
                {
                    "demo_question": "Q non nested",
                    "demo_sql": "SELECT department_name, COUNT(*) FROM products GROUP BY department_name",
                    "difficulty_llm": "NON_NESTED",
                    "difficulty_rule": "NON_NESTED",
                    "meta": {},
                },
                {
                    "demo_question": "Q nested",
                    "demo_sql": "WITH x AS (SELECT department_name FROM products) SELECT COUNT(*) FROM x",
                    "difficulty_llm": "NESTED",
                    "difficulty_rule": "NESTED",
                    "meta": {},
                },
            ]
        },
    )

    manifest_path = tmp_path / "manifest.yaml"
    manifest_path.write_text(
        "\n".join(
            [
                "pack_id: triage_fixture",
                "title: Fixture triage pack",
                "focus: all",
                f"benchmark_path: {benchmark_path.as_posix()}",
                "methods:",
                f"  B1: {b1_run.as_posix()}",
                f"  P1: {p1_run.as_posix()}",
                "question_ids:",
                "  - Q1",
                "  - Q2",
                "  - Q3",
                "  - Q4",
                "notes:",
                "  - fixture",
                "",
            ],
            ),
        encoding="utf-8",
    )
    return manifest_path

def test_build_pack_covers_discordant_cases(workspace_tmp: Path):
    manifest = load_manifest(_make_manifest(workspace_tmp))
    summary = build_pack(manifest, output_root=workspace_tmp / "artifacts" / "triage")

    assert summary["question_count"] == 4
    outcomes = {row["id"]: row["pair_outcome"] for row in summary["questions"]}
    assert outcomes["Q1"] == "b1_only"
    assert outcomes["Q2"] == "p1_only"
    assert outcomes["Q3"] == "both_wrong"
    assert outcomes["Q4"] == "both_correct"

    output_dir = workspace_tmp / "artifacts" / "triage" / "triage_fixture"
    case_md = (output_dir / "cases" / "Q1.md").read_text(encoding="utf-8")
    assert "Selected Demo Previews" in case_md
    assert "Filter Drop Reasons" in case_md
    assert "generated demo quality issue" in case_md

    q4_md = (output_dir / "cases" / "Q4.md").read_text(encoding="utf-8")
    assert "benchmark_metadata_gap" in q4_md


def test_cli_build_and_summarize_smoke(workspace_tmp: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    manifest_path = _make_manifest(workspace_tmp)
    output_root = workspace_tmp / "artifacts" / "triage"

    monkeypatch.setattr(sys, "argv", ["build_pack", "--manifest", str(manifest_path), "--output-root", str(output_root)])
    build_pack_main()
    build_out = capsys.readouterr().out
    assert "pack_id=triage_fixture" in build_out

    output_dir = output_root / "triage_fixture"
    assert (output_dir / "summary.json").exists()
    assert (output_dir / "summary.md").exists()
    assert (output_dir / "questions.csv").exists()
    assert (output_dir / "suspicions_by_tag.csv").exists()
    assert (output_dir / "cases" / "Q1.md").exists()

    monkeypatch.setattr(sys, "argv", ["summarize", "--manifest", str(manifest_path), "--output-root", str(output_root)])
    summarize_main()
    summarize_out = capsys.readouterr().out
    assert "question_count=4" in summarize_out
