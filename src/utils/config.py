"""Load protocol_v1.yaml and resolve paths relative to the project root."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml


def project_root() -> Path:
    """Return the project root (parent of `src/`)."""
    return Path(__file__).resolve().parents[2]


@lru_cache(maxsize=1)
def load_protocol(config_path: str | None = None) -> dict[str, Any]:
    """Load and cache `configs/protocol_v1.yaml`."""
    p = Path(config_path) if config_path else project_root() / "configs" / "protocol_v1.yaml"
    with open(p, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def resolve_path(rel: str) -> Path:
    """Resolve a path from protocol.paths against the project root."""
    return project_root() / rel


def load_text(rel: str) -> str:
    """Read a text file relative to project root."""
    return resolve_path(rel).read_text(encoding="utf-8")
