"""Run the persistent background worker process."""
from __future__ import annotations

import argparse
import signal
import threading

from backend.workers.service import worker_loop


def main() -> None:
    parser = argparse.ArgumentParser(description="Self-Evolving AI background worker")
    parser.add_argument("--once", action="store_true", help="Process at most one available job, then exit")
    parser.add_argument("--poll", type=float, default=None, help="Poll interval in seconds")
    args = parser.parse_args()
    stop = threading.Event()

    def _handle(signum, frame):  # pragma: no cover - signal path
        stop.set()

    signal.signal(signal.SIGTERM, _handle)
    signal.signal(signal.SIGINT, _handle)
    result = worker_loop(stop_event=stop, poll_seconds=args.poll, once=args.once)
    print(f"Worker stopped. Jobs processed: {result['processed']}")


if __name__ == "__main__":
    main()
