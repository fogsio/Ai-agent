"""Checkpoint inspection and restore helpers."""
from __future__ import annotations

from pathlib import Path

import torch

from intelligence.tokenizer.bpe import ByteBPETokenizer


def inspect_checkpoint(path: str | Path) -> dict:
    payload = torch.load(Path(path), map_location="cpu", weights_only=False)
    return {
        "step": payload.get("step"),
        "parameter_count": payload.get("parameter_count"),
        "model_config": payload.get("model_config"),
        "history_points": len(payload.get("history", [])),
        "vocab_size": payload.get("tokenizer", {}).get("vocab_size"),
    }


def restore_checkpoint_weights(path: str | Path, target_model) -> None:
    payload = torch.load(Path(path), map_location="cpu", weights_only=False)
    target_model.load_state_dict(payload["model"])


def load_tokenizer_from_checkpoint(path: str | Path) -> ByteBPETokenizer:
    payload = torch.load(Path(path), map_location="cpu", weights_only=False)
    return ByteBPETokenizer.from_dict(payload["tokenizer"])
