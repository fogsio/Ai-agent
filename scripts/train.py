"""Train the original neural model from scratch on a JSONL corpus (standalone, no database).

Usage:
  python scripts/train.py --corpus datasets/seed_corpus.jsonl --output data/manual_model --steps 120
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from intelligence.training.data import load_jsonl_texts
from intelligence.training.train import train_model


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus", default="datasets/seed_corpus.jsonl")
    parser.add_argument("--output", default="data/manual_model")
    parser.add_argument("--steps", type=int, default=160)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--block-size", type=int, default=96)
    parser.add_argument("--n-layer", type=int, default=2)
    parser.add_argument("--n-head", type=int, default=4)
    parser.add_argument("--n-embd", type=int, default=96)
    parser.add_argument("--vocab-size", type=int, default=320)
    parser.add_argument("--seed", type=int, default=1337)
    parser.add_argument("--resume", default=None, help="Checkpoint path; continues from it instead of random initialization")
    parser.add_argument("--lr", type=float, default=0.003)
    args = parser.parse_args()
    texts = load_jsonl_texts(args.corpus)
    if args.resume:
        from intelligence.training.train import resume_training

        result = resume_training(args.resume, texts, args.output, additional_steps=args.steps)
    else:
        result = train_model(texts, args.output, {
            "steps": args.steps, "batch_size": args.batch_size, "block_size": args.block_size,
            "n_layer": args.n_layer, "n_head": args.n_head, "n_embd": args.n_embd,
            "vocab_size": args.vocab_size, "seed": args.seed, "learning_rate": args.lr,
        })
    summary = {k: v for k, v in result.items() if k != "history"}
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
