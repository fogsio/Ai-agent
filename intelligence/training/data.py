"""Dataset loading and deterministic batching for language-model training."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import torch

from intelligence.tokenizer.bpe import ByteBPETokenizer


def load_jsonl_texts(path: str | Path) -> list[str]:
    texts: list[str] = []
    with Path(path).open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            item = json.loads(line)
            text = item.get("text", "")
            if text:
                texts.append(text)
    return texts


def split_by_group(items: list[dict], train_ratio: float = 0.8, val_ratio: float = 0.1) -> tuple[list, list, list]:
    """Split without leaking related examples (same source_group) across splits."""
    groups: dict[str, list[dict]] = {}
    for item in items:
        groups.setdefault(str(item.get("source_group") or item.get("group") or item.get("conversation_id") or item.get("id") or item.get("input", "")), []).append(item)
    ordered = sorted(groups.items(), key=lambda kv: hashlib.sha256(kv[0].encode()).hexdigest())
    n = len(ordered)
    n_train = max(1, int(n * train_ratio)) if n > 2 else n
    n_val = max(1, int(n * val_ratio)) if n - n_train > 1 else max(0, n - n_train - 1)
    train: list[dict] = []
    val: list[dict] = []
    test: list[dict] = []
    for i, (_, group) in enumerate(ordered):
        target = train if i < n_train else (val if i < n_train + n_val else test)
        target.extend(group)
    # Never copy examples between splits. With too few groups a split may be empty by design.
    return train, val, test


def encode_corpus(tokenizer: ByteBPETokenizer, texts: list[str]) -> list[int]:
    stream: list[int] = []
    for text in texts:
        stream.extend(tokenizer.encode(text, add_end=True))
    return stream


def batch_from_stream(stream: torch.Tensor, batch_size: int, block_size: int, generator: torch.Generator):
    if stream.numel() <= block_size + 1:
        raise ValueError("token stream is too short for the configured block_size")
    max_start = stream.numel() - block_size - 1
    starts = torch.randint(0, max_start, (batch_size,), generator=generator)
    offsets = torch.arange(block_size + 1)
    windows = stream[starts[:, None] + offsets[None, :]]
    return windows[:, :-1], windows[:, 1:]


@torch.no_grad()
def evaluate_stream(model, stream: list[int], block_size: int, batch_size: int, device) -> dict:
    if len(stream) < 2:
        return {"loss": None, "perplexity": None, "token_accuracy": None, "tokens": 0}
    data = torch.tensor(stream, dtype=torch.long)
    total_loss = 0.0
    correct = 0
    total = 0
    model.eval()
    max_start = len(stream) - block_size - 1
    if max_start < 0:
        # Pad short streams so evaluation still works.
        pad = torch.full((block_size + 1 - len(stream),), 256, dtype=torch.long)
        data = torch.cat([data, pad])
        max_start = 0
    starts = list(range(0, max_start + 1, block_size))
    for i in range(0, len(starts), batch_size):
        batch_starts = torch.tensor(starts[i : i + batch_size])
        offsets = torch.arange(block_size + 1)
        windows = data[batch_starts[:, None] + offsets[None, :]]
        x, y = windows[:, :-1], windows[:, 1:]
        logits, loss = model(x.to(device), y.to(device))
        n_tokens = y.numel()
        total_loss += float(loss.item()) * n_tokens
        correct += int((logits.argmax(dim=-1) == y.to(device)).sum().item())
        total += n_tokens
    if total == 0:
        return {"loss": None, "perplexity": None, "token_accuracy": None, "tokens": 0}
    avg = total_loss / total
    return {
        "loss": round(avg, 6),
        "perplexity": round(float(torch.exp(torch.tensor(min(avg, 20.0))).item()), 4),
        "token_accuracy": round(correct / total, 6),
        "tokens": total,
    }
