"""Inference and evaluation using only checkpoints trained by this project."""
from __future__ import annotations

import threading
from pathlib import Path

import torch

from intelligence.models.tiny_transformer import ModelConfig, TinyTransformerLM
from intelligence.tokenizer.bpe import END_ID, ByteBPETokenizer
from intelligence.training.data import encode_corpus, evaluate_stream

_ENGINE_CACHE: dict[str, "NeuralEngine"] = {}
_CACHE_LOCK = threading.Lock()


class NeuralEngine:
    def __init__(self, model_dir: str | Path):
        self.model_dir = Path(model_dir)
        checkpoint = self.model_dir / "checkpoint.pt"
        if not checkpoint.exists():
            raise FileNotFoundError(f"no trained checkpoint at {checkpoint}")
        payload = torch.load(checkpoint, map_location="cpu", weights_only=False)
        self.config = ModelConfig(**payload["model_config"])
        self.tokenizer = ByteBPETokenizer.from_dict(payload["tokenizer"])
        self.model = TinyTransformerLM(self.config)
        self.model.load_state_dict(payload["model"])
        self.model.eval()
        self.parameter_count = int(payload.get("parameter_count") or self.model.parameter_count())
        self.step = int(payload.get("step", 0))
        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        self.model.to(self.device)
        self._lock = threading.Lock()
        self.metrics = {}
        metrics_path = self.model_dir / "metrics.json"
        if metrics_path.exists():
            import json

            self.metrics = json.loads(metrics_path.read_text(encoding="utf-8"))

    def generate(self, prompt: str, max_new_tokens: int = 40, temperature: float = 0.7, top_k: int = 30) -> dict:
        ids = self.tokenizer.encode(prompt) or [END_ID]
        ids = ids[-self.config.block_size :]
        idx = torch.tensor([ids], dtype=torch.long, device=self.device)
        with self._lock:
            out = self.model.generate(idx, max_new_tokens=max_new_tokens, temperature=temperature, top_k=top_k, end_token_id=END_ID)
        new_ids = out[0, len(ids) :].tolist()
        return {
            "prompt": prompt,
            "completion": self.tokenizer.decode(new_ids),
            "full_text": self.tokenizer.decode(out[0].tolist()),
            "generated_token_ids": new_ids,
            "generated_tokens": len(new_ids),
            "model_step": self.step,
        }

    def evaluate(self, texts: list[str]) -> dict:
        with self._lock:
            stream = encode_corpus(self.tokenizer, texts)
            return evaluate_stream(self.model, stream, self.config.block_size, 8, self.device)

    def tokenize(self, text: str) -> list[int]:
        return self.tokenizer.encode(text)

    def detokenize(self, ids: list[int]) -> str:
        return self.tokenizer.decode(ids)


def load_engine(model_dir: str | Path) -> NeuralEngine:
    key = str(Path(model_dir).resolve())
    with _CACHE_LOCK:
        if key not in _ENGINE_CACHE:
            _ENGINE_CACHE[key] = NeuralEngine(model_dir)
        return _ENGINE_CACHE[key]


def clear_engine_cache() -> None:
    with _CACHE_LOCK:
        _ENGINE_CACHE.clear()
