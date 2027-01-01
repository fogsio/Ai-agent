"""Unit tests for the original tokenizer, transformer, training loop, checkpoints and resume."""
from __future__ import annotations

import random

import pytest
import torch

from intelligence.inference.engine import NeuralEngine
from intelligence.models.tiny_transformer import ModelConfig, TinyTransformerLM
from intelligence.tokenizer.bpe import END_ID, ByteBPETokenizer
from intelligence.training.train import DEFAULT_CONFIG, resume_training, train_model


def tiny_texts() -> list[str]:
    rng = random.Random(11)
    lines = []
    for i in range(24):
        a, b = rng.randint(2, 30), rng.randint(2, 30)
        lines.append(f"User: calculate {a} + {b}\nAssistant: The result of {a} + {b} is {a + b}.")
    lines += [
        "User: Remember that my project is called Atlas.\nAssistant: Saved to your private memory.",
        "User: Schedule a task: review approvals.\nAssistant: The task is scheduled.",
    ]
    return lines


TINY_TRAIN = {
    "vocab_size": 280, "block_size": 24, "n_layer": 1, "n_head": 2, "n_embd": 32,
    "steps": 25, "batch_size": 8, "learning_rate": 0.01, "min_lr": 0.001, "warmup_steps": 3,
    "eval_interval": 10, "eval_batch_size": 4, "seed": 5,
}


def test_bpe_tokenizer_learns_merges_and_roundtrips_unicode():
    tok = ByteBPETokenizer().train(["low lower lowest " * 20, "low lower " * 10], vocab_size=280)
    assert 257 < tok.vocab_size <= 280  # stops early when no pair occurs at least twice
    assert len(tok.merges) == tok.vocab_size - 257
    assert len(tok.merges) > 0
    sample = "low lower lowest café — 東京 🚀"
    ids = tok.encode(sample, add_end=True)
    assert ids[-1] == END_ID
    assert tok.decode(ids) == sample
    assert tok.encode(sample) != list(sample.encode("utf-8"))  # merges are actually used
    around = ByteBPETokenizer.from_dict(tok.to_dict())
    assert around.encode(sample) == ids[:-1]
    assert around.decode(ids) == sample
    with pytest.raises(ValueError):
        ByteBPETokenizer().train(["x"], vocab_size=200)


def test_model_random_initialization_forward_and_gradients():
    cfg = ModelConfig(vocab_size=64, block_size=16, n_layer=2, n_head=2, n_embd=32)
    torch.manual_seed(1)
    model_a = TinyTransformerLM(cfg)
    torch.manual_seed(2)
    model_b = TinyTransformerLM(cfg)
    # Different seeds must produce different original random weights.
    assert not torch.allclose(model_a.token_embedding.weight, model_b.token_embedding.weight)
    assert model_a.parameter_count() > 1000

    x = torch.randint(0, 64, (2, 10))
    y = torch.randint(0, 64, (2, 10))
    logits, loss = model_a(x, y)
    assert logits.shape == (2, 10, 64)
    assert torch.isfinite(loss)
    before = model_a.blocks[0].attn.qkv.weight.detach().clone()
    optimizer = model_a.configure_optimizers(0.01, 0.01)
    optimizer.zero_grad()
    loss.backward()
    grads = [p.grad for p in model_a.parameters() if p.grad is not None]
    assert grads and any(float(g.abs().sum()) > 0 for g in grads)
    optimizer.step()
    assert not torch.allclose(before, model_a.blocks[0].attn.qkv.weight)
    with pytest.raises(ValueError):
        model_a(torch.randint(0, 64, (1, cfg.block_size + 1)))


def test_training_reduces_loss_updates_weights_and_checkpoint_roundtrips(tmp_path):
    out = tmp_path / "tiny"
    result = train_model(tiny_texts(), out, TINY_TRAIN)
    history = result["history"]
    assert result["step"] == 25
    assert result["parameter_count"] > 1000
    assert result["val_loss"] is not None and result["val_loss"] == result["val_loss"]  # finite
    first = sum(h["train_loss"] for h in history[:5]) / 5
    last = sum(h["train_loss"] for h in history[-5:]) / 5
    assert last < first, (first, last)
    for name in ("checkpoint.pt", "config.json", "tokenizer.json", "metrics.json"):
        assert (out / name).exists()

    payload = torch.load(out / "checkpoint.pt", map_location="cpu", weights_only=False)
    assert payload["step"] == 25
    assert payload["parameter_count"] == result["parameter_count"]
    second = train_model(tiny_texts(), tmp_path / "tiny_repeat", TINY_TRAIN)
    assert second["val_loss"] == pytest.approx(result["val_loss"], rel=1e-9, abs=1e-9)

    engine_a = NeuralEngine(out)
    engine_b = NeuralEngine(out)
    assert engine_a.parameter_count == result["parameter_count"]
    assert not torch.allclose(payload["model"]["token_embedding.weight"], torch.zeros_like(payload["model"]["token_embedding.weight"]))
    eval_a = engine_a.evaluate(tiny_texts()[:4])
    eval_b = engine_b.evaluate(tiny_texts()[:4])
    assert eval_a == eval_b
    assert eval_a["tokens"] > 0 and eval_a["loss"] is not None
    gen = engine_a.generate("User: calculate 2 + 2", max_new_tokens=8, temperature=0.7)
    assert isinstance(gen["completion"], str)
    assert gen["generated_tokens"] <= 8
    assert len(engine_a.tokenize("hello")) > 0


def test_resume_training_continues_from_checkpoint(tmp_path):
    out = tmp_path / "resume"
    cfg = dict(TINY_TRAIN)
    cfg["steps"] = 8
    first = train_model(tiny_texts(), out, cfg)
    assert first["step"] == 8
    resumed = resume_training(out / "checkpoint.pt", tiny_texts(), out, additional_steps=5)
    assert resumed["step"] == 13
    assert resumed["parameter_count"] == first["parameter_count"]
    assert len(resumed["history"]) == 13
    payload = torch.load(out / "checkpoint.pt", map_location="cpu", weights_only=False)
    assert payload["step"] == 13
