"""Tests for triage manifest loading and validation."""

from __future__ import annotations

import shutil
import uuid
from pathlib import Path

import pytest

from src.triage.manifest import load_manifest


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def workspace_tmp() -> Path:
    base = Path.cwd() / "scratch" / "pytest_triage_manifest" / uuid.uuid4().hex
    base.mkdir(parents=True, exist_ok=True)
    try:
        yield base
    finally:
        shutil.rmtree(base, ignore_errors=True)


def test_load_manifest_reads_fields(workspace_tmp: Path):
    benchmark = workspace_tmp / "benchmark.jsonl"
    benchmark.write_text("{}", encoding="utf-8")
    b1_run = workspace_tmp / "B1"
    p1_run = workspace_tmp / "P1"
    _write_text(b1_run / "predictions.jsonl", "{}\n")
    _write_text(p1_run / "predictions.jsonl", "{}\n")
    manifest_path = workspace_tmp / "manifest.yaml"
    _write_text(
        manifest_path,
        "\n".join(
            [
                "pack_id: demo_pack",
                "title: Demo pack",
                "focus: b1_only",
                f"benchmark_path: {benchmark.as_posix()}",
                "methods:",
                f"  B1: {b1_run.as_posix()}",
                f"  P1: {p1_run.as_posix()}",
                "question_ids:",
                "  - Q1",
                "notes:",
                "  - hello",
                "",
            ]
        ),
    )

    manifest = load_manifest(manifest_path)

    assert manifest.pack_id == "demo_pack"
    assert manifest.focus == "b1_only"
    assert manifest.question_ids == ["Q1"]
    assert manifest.notes == ["hello"]
    assert manifest.methods["B1"].predictions_path == b1_run / "predictions.jsonl"


def test_load_manifest_fails_when_predictions_missing(workspace_tmp: Path):
    benchmark = workspace_tmp / "benchmark.jsonl"
    benchmark.write_text("{}", encoding="utf-8")
    manifest_path = workspace_tmp / "manifest.yaml"
    _write_text(
        manifest_path,
        "\n".join(
            [
                "pack_id: broken_pack",
                "title: Broken pack",
                "focus: b1_only",
                f"benchmark_path: {benchmark.as_posix()}",
                "methods:",
                f"  B1: {(workspace_tmp / 'B1').as_posix()}",
                f"  P1: {(workspace_tmp / 'P1').as_posix()}",
                "",
            ]
        ),
    )

    with pytest.raises(FileNotFoundError, match="Run dir not found|predictions.jsonl"):
        load_manifest(manifest_path)
