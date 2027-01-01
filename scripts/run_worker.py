"""Start the persistent background worker.

Usage:
  python scripts/run_worker.py
  python scripts/run_worker.py --once
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.workers.runner import main

if __name__ == "__main__":
    main()
