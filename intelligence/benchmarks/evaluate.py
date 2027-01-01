"""Evaluate a saved checkpoint on a JSONL corpus and report honest metrics."""
from __future__ import annotations

import argparse
import json

from intelligence.inference.engine import NeuralEngine
from intelligence.training.data import load_jsonl_texts


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-dir", required=True)
    parser.add_argument("--corpus", default="datasets/seed_corpus.jsonl")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    engine = NeuralEngine(args.model_dir)
    texts = load_jsonl_texts(args.corpus)
    metrics = engine.evaluate(texts)
    report = {
        "model_dir": args.model_dir,
        "step": engine.step,
        "parameter_count": engine.parameter_count,
        "corpus_examples": len(texts),
        "metrics": metrics,
    }
    print(json.dumps(report, indent=2) if args.json else report)


if __name__ == "__main__":
    main()
