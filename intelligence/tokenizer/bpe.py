"""Original byte-level BPE tokenizer. It starts from raw bytes and learns merges."""
from __future__ import annotations

import base64
import json
from collections import Counter
from pathlib import Path

END_TOKEN = "<|end|>"
END_ID = 256


class ByteBPETokenizer:
    def __init__(self) -> None:
        # id -> raw bytes for the token. Special end token maps to b"".
        self.pieces: list[bytes] = [bytes([i]) for i in range(256)] + [b""]
        self.merges: list[tuple[int, int]] = []
        self._merge_rank: dict[tuple[int, int], tuple[int, int]] = {}

    @property
    def vocab_size(self) -> int:
        return len(self.pieces)

    def _rebuild_ranks(self) -> None:
        self._merge_rank = {}
        for index, (a, b) in enumerate(self.merges):
            merged_id = 257 + index
            self._merge_rank[(a, b)] = (index, merged_id)

    def train(self, texts: list[str], vocab_size: int = 320) -> "ByteBPETokenizer":
        if vocab_size < 257:
            raise ValueError("vocab_size must be at least 257")
        sequences: list[list[int]] = [list(text.encode("utf-8")) for text in texts if text]
        # Add END delimiter so the model learns document boundaries.
        self.pieces = [bytes([i]) for i in range(256)] + [b""]
        self.merges = []
        target_merges = vocab_size - 257
        for _ in range(target_merges):
            counts: Counter[tuple[int, int]] = Counter()
            for seq in sequences:
                for a, b in zip(seq, seq[1:]):
                    counts[(a, b)] += 1
            if not counts:
                break
            pair, count = counts.most_common(1)[0]
            if count < 2:
                break
            new_id = len(self.pieces)
            a, b = pair
            self.pieces.append(self.pieces[a] + self.pieces[b])
            self.merges.append(pair)
            for i, seq in enumerate(sequences):
                out: list[int] = []
                j = 0
                while j < len(seq):
                    if j + 1 < len(seq) and seq[j] == a and seq[j + 1] == b:
                        out.append(new_id)
                        j += 2
                    else:
                        out.append(seq[j])
                        j += 1
                sequences[i] = out
        self._rebuild_ranks()
        return self

    def encode(self, text: str, add_end: bool = False) -> list[int]:
        seq = list(text.encode("utf-8"))
        while len(seq) >= 2:
            best_pair: tuple[int, int] | None = None
            best_rank = 10**9
            for pair in zip(seq, seq[1:]):
                rank = self._merge_rank.get(pair)
                if rank is not None and rank[0] < best_rank:
                    best_rank = rank[0]
                    best_pair = pair
            if best_pair is None:
                break
            _, merged_id = self._merge_rank[best_pair]
            a, b = best_pair
            out: list[int] = []
            j = 0
            while j < len(seq):
                if j + 1 < len(seq) and seq[j] == a and seq[j + 1] == b:
                    out.append(merged_id)
                    j += 2
                else:
                    out.append(seq[j])
                    j += 1
            seq = out
        if add_end:
            seq.append(END_ID)
        return seq

    def decode(self, ids: list[int], skip_special: bool = True) -> str:
        chunks: list[bytes] = []
        for token_id in ids:
            if token_id == END_ID:
                if not skip_special:
                    chunks.append(b"\n")
                continue
            if 0 <= token_id < len(self.pieces):
                chunks.append(self.pieces[token_id])
        return b"".join(chunks).decode("utf-8", errors="replace")

    def to_dict(self) -> dict:
        return {
            "type": "byte_bpe",
            "version": 1,
            "vocab_size": self.vocab_size,
            "end_id": END_ID,
            "merges": [list(pair) for pair in self.merges],
            "pieces": [base64.b64encode(p).decode("ascii") for p in self.pieces],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "ByteBPETokenizer":
        tok = cls()
        tok.pieces = [base64.b64decode(p) for p in data["pieces"]]
        tok.merges = [tuple(pair) for pair in data["merges"]]
        tok._rebuild_ranks()
        return tok

    def save(self, path: str | Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), ensure_ascii=False), encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path) -> "ByteBPETokenizer":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))
