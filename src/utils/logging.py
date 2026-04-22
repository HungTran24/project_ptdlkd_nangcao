"""Structured logging with per-run file handler.

Usage:
    from src.utils.logging import get_logger, setup_run_logger

    logger = setup_run_logger("P1", run_dir)
    logger.info("processing question %s", qid)
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

_CONFIGURED: set[str] = set()


def get_logger(name: str) -> logging.Logger:
    """Get a logger with a single stderr handler (idempotent)."""
    logger = logging.getLogger(name)
    if name in _CONFIGURED:
        return logger
    logger.setLevel(logging.INFO)
    handler = logging.StreamHandler(sys.stderr)
    fmt = logging.Formatter(
        "%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )
    handler.setFormatter(fmt)
    logger.addHandler(handler)
    logger.propagate = False
    _CONFIGURED.add(name)
    return logger


def setup_run_logger(name: str, run_dir: str | Path) -> logging.Logger:
    """Attach a FileHandler pointing at `<run_dir>/run.log` in addition to stderr."""
    logger = get_logger(name)
    run_dir = Path(run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    log_path = run_dir / "run.log"
    for h in logger.handlers:
        if isinstance(h, logging.FileHandler) and Path(h.baseFilename) == log_path:
            return logger
    fh = logging.FileHandler(log_path, encoding="utf-8")
    fh.setLevel(logging.INFO)
    fh.setFormatter(
        logging.Formatter(
            "%(asctime)s | %(levelname)s | %(name)s | %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%S",
        )
    )
    logger.addHandler(fh)
    return logger
