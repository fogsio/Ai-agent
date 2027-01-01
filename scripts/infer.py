"""Run inference with a project-trained checkpoint.

Usage:
  python scripts/infer.py --model-dir data/models/versions/<version> --prompt "User: calculate 2 + 2" --max-new-tokens 32
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from intelligence.inference.engine import NeuralEngine


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-dir", required=True)
    parser.add_argument("--prompt", required=True)
    parser.add_argument("--max-new-tokens", type=int, default=32)
    parser.add_argument("--temperature", type=float, default=0.7)
    parser.add_argument("--top-k", type=int, default=25)
    args = parser.parse_args()
    engine = NeuralEngine(args.model_dir)
    result = engine.generate(args.prompt, args.max_new_tokens, args.temperature, args.top_k)
    result["parameter_count"] = engine.parameter_count
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
