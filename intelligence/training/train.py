"""Training and resumption loops for the original tiny transformer."""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

import torch

from intelligence.models.tiny_transformer import ModelConfig, TinyTransformerLM
from intelligence.tokenizer.bpe import ByteBPETokenizer
from intelligence.training.data import (
    batch_from_stream,
    encode_corpus,
    evaluate_stream,
)

DEFAULT_CONFIG = {
    "vocab_size": 320,
    "block_size": 96,
    "n_layer": 2,
    "n_head": 4,
    "n_embd": 96,
    "dropout": 0.0,
    "steps": 160,
    "batch_size": 16,
    "learning_rate": 0.003,
    "min_lr": 0.0001,
    "warmup_steps": 20,
    "weight_decay": 0.01,
    "grad_clip": 1.0,
    "eval_interval": 20,
    "eval_batch_size": 8,
    "seed": 1337,
    "val_fraction": 0.1,
}


def _seed_everything(seed: int) -> None:
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def _lr_at(step: int, config: dict) -> float:
    warmup = max(1, int(config.get("warmup_steps", 0)))
    total = max(1, int(config["steps"]))
    base = float(config["learning_rate"])
    minimum = float(config.get("min_lr", base * 0.05))
    if step < warmup:
        return base * (step + 1) / warmup
    progress = min(1.0, (step - warmup) / max(1, total - warmup))
    return minimum + 0.5 * (base - minimum) * (1 + math.cos(math.pi * progress))


def _prepare_texts(texts: list[str], val_fraction: float) -> tuple[list[str], list[str]]:
    texts = [t for t in texts if t.strip()]
    if len(texts) < 2:
        raise ValueError("at least two texts are required")
    n_val = max(1, min(len(texts) - 1, int(round(len(texts) * val_fraction))))
    return texts[:-n_val], texts[-n_val:]


def _save_artifacts(output_dir: Path, model, optimizer, config: dict, tokenizer: ByteBPETokenizer, step: int, history: list, rng_state, final: bool = False) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    ckpt_path = output_dir / ("checkpoint.pt" if final else f"checkpoint_step_{step}.pt")
    torch.save(
        {
            "model": model.state_dict(),
            "optimizer": optimizer.state_dict() if optimizer is not None else None,
            "step": step,
            "config": config,
            "model_config": model.cfg.to_dict(),
            "tokenizer": tokenizer.to_dict(),
            "history": history,
            "torch_rng_state": rng_state,
            "parameter_count": model.parameter_count(),
        },
        ckpt_path,
    )
    (output_dir / "config.json").write_text(json.dumps(model.cfg.to_dict(), indent=2), encoding="utf-8")
    tokenizer.save(output_dir / "tokenizer.json")
    (output_dir / "training_config.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
    (output_dir / "metrics.json").write_text(json.dumps({"step": step, "history": history}, indent=2), encoding="utf-8")
    return ckpt_path


def _run_loop(model, optimizer, tokenizer, train_stream, val_stream, config, output_dir, start_step, history, rng_state, progress_cb=None, checkpoint_cb=None) -> dict:
    device = torch.device("cuda" if torch.cuda.is_available() and config.get("device", "auto") != "cpu" else "cpu")
    model.to(device)
    block_size = model.cfg.block_size
    total_steps = int(config["steps"])
    batch_size = int(config["batch_size"])
    eval_interval = max(1, int(config.get("eval_interval", 20)))
    generator = torch.Generator().manual_seed(int(config["seed"]))
    if rng_state is not None:
        generator.set_state(rng_state)
    train_tensor = torch.tensor(train_stream, dtype=torch.long)
    run = TrainingClock()
    model.train()
    final_val = None
    while start_step < total_steps:
        lr = _lr_at(start_step, config)
        for group in optimizer.param_groups:
            group["lr"] = lr
        x, y = batch_from_stream(train_tensor, batch_size, block_size, generator)
        x, y = x.to(device), y.to(device)
        optimizer.zero_grad(set_to_none=True)
        _, loss = model(x, y)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), float(config.get("grad_clip", 1.0)))
        optimizer.step()
        step = start_step + 1
        history.append({"step": step, "train_loss": round(float(loss.item()), 6), "lr": round(lr, 8)})
        start_step = step
        if progress_cb:
            progress_cb(step / total_steps, {"step": step, "train_loss": history[-1]["train_loss"]})
        if step % eval_interval == 0 or step == total_steps:
            val = evaluate_stream(model, val_stream, block_size, int(config.get("eval_batch_size", 8)), device)
            final_val = val
            history[-1]["val_loss"] = val["loss"]
            history[-1]["val_perplexity"] = val["perplexity"]
            history[-1]["val_token_accuracy"] = val["token_accuracy"]
            model.train()
        if checkpoint_cb and (step % max(eval_interval * 2, 40) == 0) and step < total_steps:
            ckpt = _save_artifacts(output_dir, model, optimizer, config, tokenizer, step, history, generator.get_state())
            checkpoint_cb(ckpt, step, final_val["loss"] if final_val else None)
    ckpt_path = _save_artifacts(output_dir, model, optimizer, config, tokenizer, start_step, history, generator.get_state(), final=True)
    if final_val is None:
        final_val = evaluate_stream(model, val_stream, block_size, int(config.get("eval_batch_size", 8)), device)
    result = {
        "checkpoint": str(ckpt_path),
        "step": start_step,
        "train_loss": history[-1]["train_loss"] if history else None,
        "val_loss": final_val["loss"],
        "val_perplexity": final_val["perplexity"],
        "val_token_accuracy": final_val["token_accuracy"],
        "val_tokens": final_val["tokens"],
        "parameter_count": model.parameter_count(),
        "device": str(device),
        "duration_seconds": run.elapsed(),
        "history": history,
        "model_config": model.cfg.to_dict(),
    }
    (output_dir / "metrics.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


class TrainingClock:
    def __init__(self) -> None:
        self.start = time.time()

    def elapsed(self) -> float:
        return round(time.time() - self.start, 3)


def train_model(
    texts: list[str],
    output_dir: str | Path,
    config: dict | None = None,
    progress_cb=None,
    checkpoint_cb=None,
) -> dict:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    cfg = dict(DEFAULT_CONFIG)
    cfg.update(config or {})
    cfg["steps"] = max(1, min(int(cfg["steps"]), 5000))
    seed = int(cfg["seed"])
    _seed_everything(seed)
    train_texts, val_texts = _prepare_texts(texts, float(cfg.get("val_fraction", 0.1)))
    tokenizer = ByteBPETokenizer().train(train_texts, int(cfg["vocab_size"]))
    model_cfg = ModelConfig(
        vocab_size=tokenizer.vocab_size,
        block_size=int(cfg["block_size"]),
        n_layer=int(cfg["n_layer"]),
        n_head=int(cfg["n_head"]),
        n_embd=int(cfg["n_embd"]),
        dropout=float(cfg.get("dropout", 0.0)),
    )
    model = TinyTransformerLM(model_cfg)
    optimizer = model.configure_optimizers(float(cfg["weight_decay"]), float(cfg["learning_rate"]))
    train_stream = encode_corpus(tokenizer, train_texts)
    val_stream = encode_corpus(tokenizer, val_texts)
    if len(train_stream) <= model_cfg.block_size + 1:
        raise ValueError("training corpus is too short for the configured block size")
    return _run_loop(model, optimizer, tokenizer, train_stream, val_stream, cfg, output_dir, 0, [], None, progress_cb, checkpoint_cb)


def resume_training(
    checkpoint_path: str | Path,
    texts: list[str],
    output_dir: str | Path | None = None,
    additional_steps: int = 20,
    progress_cb=None,
    checkpoint_cb=None,
) -> dict:
    checkpoint_path = Path(checkpoint_path)
    payload = torch.load(checkpoint_path, map_location="cpu", weights_only=False)
    cfg = dict(DEFAULT_CONFIG)
    cfg.update(payload["config"])
    cfg["steps"] = int(payload["step"]) + max(1, int(additional_steps))
    cfg["warmup_steps"] = 0
    output_dir = Path(output_dir) if output_dir else checkpoint_path.parent
    tokenizer = ByteBPETokenizer.from_dict(payload["tokenizer"])
    model = TinyTransformerLM(ModelConfig(**payload["model_config"]))
    model.load_state_dict(payload["model"])
    optimizer = model.configure_optimizers(float(cfg["weight_decay"]), float(cfg["learning_rate"]))
    if payload.get("optimizer"):
        optimizer.load_state_dict(payload["optimizer"])
    train_texts, val_texts = _prepare_texts(texts, float(cfg.get("val_fraction", 0.1)))
    train_stream = encode_corpus(tokenizer, train_texts)
    val_stream = encode_corpus(tokenizer, val_texts)
    history = list(payload.get("history", []))
    return _run_loop(
        model, optimizer, tokenizer, train_stream, val_stream, cfg, output_dir, int(payload["step"]),
        history, payload.get("torch_rng_state"), progress_cb, checkpoint_cb,
    )
