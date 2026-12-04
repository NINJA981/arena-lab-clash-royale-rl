"""Appends decisions.jsonl lines in the shared contract's shape (contracts.py)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from actions import decode, heatmap, top_actions
from contracts import GameView, Play


class DecisionLog:
    def __init__(self, path: str | Path, truncate: bool = True):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if truncate:
            self.path.write_text("", encoding="utf-8")
        self._f = self.path.open("a", encoding="utf-8", buffering=1)  # line buffered

    def record(self, t: float, view: GameView, probs: np.ndarray, action: int,
               latency_ms: dict, strategy: dict | None = None, extra: dict | None = None) -> dict:  # fmt: skip
        hand = list(view.hand)
        d = decode(action, len(hand))
        chosen = None
        if isinstance(d, Play):
            chosen = {"slot": d.slot, "card": hand[d.slot] if d.slot < len(hand) else None,
                      "tx": d.tx, "ty": d.ty}  # fmt: skip
        line = {
            "t": round(float(t), 3),
            "elixir": round(float(view.elixir), 2),
            "hand": hand,
            "towers": {k: round(float(v), 4) for k, v in view.towers.items()},
            "top": top_actions(probs, hand, 5),
            "chosen": chosen,
            "heat": np.round(heatmap(probs, len(hand)), 5).tolist(),
            "strategy": strategy,
            "latency_ms": {k: round(float(v), 2) for k, v in latency_ms.items()},
        }
        if extra:
            line.update(extra)
        self._f.write(json.dumps(line) + "\n")
        return line

    def close(self) -> None:
        self._f.close()
