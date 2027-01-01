"""Resume training from a saved checkpoint.

Usage:
  python scripts/resume_training.py --checkpoint data/manual_model/checkpoint.pt --corpus datasets/seed_corpus.jsonl --steps 40 --output data/manual_model
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from intelligence.training.data import load_jsonl_texts
from intelligence.training.train import resume_training


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--checkpoint", required=True)
    parser.add_argument("--corpus", default="datasets/seed_corpus.jsonl")
    parser.add_argument("--output", default=None)
    parser.add_argument("--steps", type=int, default=20)
    args = parser.parse_args()
    result = resume_training(args.checkpoint, load_jsonl_texts(args.corpus), args.output, additional_steps=args.steps)
    print(json.dumps({k: v for k, v in result.items() if k != "history"}, indent=2))


if __name__ == "__main__":
    main()
