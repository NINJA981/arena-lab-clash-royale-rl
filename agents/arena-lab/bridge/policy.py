"""Loads a train.py checkpoint as a policy over v4 seat observations."""

from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
import torch

from common import DEFAULT_DECK, DEFAULT_METADATA, load_schema


def _metadata_for(path: Path, ck: dict) -> dict:
    if ck.get("metadata"):
        return ck["metadata"]
    for candidate in (path.parent / "metadata.json", DEFAULT_METADATA):
        if candidate.exists():
            return json.loads(candidate.read_text(encoding="utf-8"))
    raise FileNotFoundError(f"no metadata for {path}")


class ModelPolicy:
    """`probs(obs, mask)` -> action probabilities; `act(obs, mask, rng, greedy)` -> action."""

    def __init__(self, checkpoint: str | Path, device: str = "cpu"):
        from train.train_ppo import Policy  # structured PPO policy

        path = Path(checkpoint)
        ck = torch.load(path, map_location=device, weights_only=False)
        a = ck.get("args", {}) or {}
        self.metadata = _metadata_for(path, ck)
        self.schema, self.vocab = load_schema(self.metadata)
        self.entities = int(ck["entities"])
        self.obs_ints = self.schema.header_ints + self.entities * self.schema.entity_ints
        self.device = torch.device(device)
        self.model = Policy(
            self.schema, len(self.vocab), self.entities, width=a.get("width", 256),
            depth=a.get("depth", 1), entity_width=a.get("entity_width", 64),
            head_width=a.get("head_width", 128),
        ).to(self.device).eval()  # fmt: skip
        self.model.load_state_dict(ck["model"])
        self.deck = (a.get("deck") or DEFAULT_DECK).split(",")
        self.name = f"{path.parent.name}/{path.name}"
        self.update = ck.get("update")
        self.parameters = ck.get("parameters") or sum(p.numel() for p in self.model.parameters())
        self.last_ms = 0.0

    def probs(self, obs: np.ndarray, mask: np.ndarray) -> np.ndarray:
        t0 = time.perf_counter()
        with torch.no_grad():
            o = torch.from_numpy(np.ascontiguousarray(obs[None, : self.obs_ints])).to(self.device)
            m = torch.from_numpy(np.asarray(mask, dtype=bool)[None]).to(self.device)
            logits, _ = self.model(o, m)
            p = torch.softmax(logits[0].double(), 0).cpu().numpy()
        self.last_ms = (time.perf_counter() - t0) * 1000
        return p

    def act(self, probs: np.ndarray, rng: np.random.Generator, greedy: bool = False) -> int:
        if greedy:
            return int(np.argmax(probs))
        odds = np.cumsum(probs)
        return int(min(np.searchsorted(odds, rng.random() * odds[-1], side="right"), len(odds) - 1))
