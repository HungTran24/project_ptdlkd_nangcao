"""Seeding helpers for reproducibility."""

from __future__ import annotations

import os
import random


def seed_all(seed: int) -> None:
    """Seed Python random + hash seed. LLM sampling seed is passed separately."""
    os.environ["PYTHONHASHSEED"] = str(seed)
    random.seed(seed)
    try:
        import numpy as np
        np.random.seed(seed)
    except ImportError:
        pass
