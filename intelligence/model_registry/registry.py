"""Filesystem and registry helpers shared by training and inference code."""
from __future__ import annotations

from pathlib import Path

from intelligence.inference.engine import NeuralEngine, load_engine


def version_dir(model_root: str | Path, version: str) -> Path:
    return Path(model_root) / "versions" / version


def active_engine(model_dir: str | Path | None) -> NeuralEngine | None:
    if not model_dir:
        return None
    path = Path(model_dir)
    if not (path / "checkpoint.pt").exists():
        return None
    try:
        return load_engine(path)
    except Exception:
        return None
