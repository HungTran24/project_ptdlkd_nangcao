"""JSONL I/O helpers. Deterministic writes (one record per line, newline-terminated)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable, Iterator


def read_jsonl(path: str | Path) -> list[dict[str, Any]]:
    """Read a JSONL file into a list of dicts. Skips blank lines."""
    out: list[dict[str, Any]] = []
    with open(path, "r", encoding="utf-8") as f:
        for lineno, raw in enumerate(f, 1):
            line = raw.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError as e:
                raise ValueError(f"{path}:{lineno} invalid JSON: {e}") from e
    return out


def iter_jsonl(path: str | Path) -> Iterator[dict[str, Any]]:
    """Lazy iterator over a JSONL file."""
    with open(path, "r", encoding="utf-8") as f:
        for lineno, raw in enumerate(f, 1):
            line = raw.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError as e:
                raise ValueError(f"{path}:{lineno} invalid JSON: {e}") from e


def write_jsonl(records: Iterable[dict[str, Any]], path: str | Path) -> int:
    """Write an iterable of dicts to JSONL. Returns count of records written."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with open(p, "w", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec, ensure_ascii=False))
            f.write("\n")
            n += 1
    return n


def append_jsonl(record: dict[str, Any], path: str | Path) -> None:
    """Atomically append a single record to JSONL. Used for checkpoint-per-question."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False))
        f.write("\n")


def load_done_ids(path: str | Path, id_key: str = "id") -> set[str]:
    """Read a JSONL predictions file and return the set of `id_key` values already present.

    Used for `--resume`: skip questions whose id is already in the file.
    Returns empty set if the file does not exist.
    """
    p = Path(path)
    if not p.exists():
        return set()
    out: set[str] = set()
    for rec in iter_jsonl(p):
        if id_key in rec:
            out.add(str(rec[id_key]))
    return out
