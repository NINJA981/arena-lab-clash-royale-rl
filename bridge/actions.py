"""engine v4 action index <-> Play, top-k and the 18x32 heatmap.

The layout (engine docs/environment.md "The action", engine_env.schema.Schema.play/decode):
  0                              wait
  1 + slot*576 + row*18 + col    play hand slot `slot` at tile (col=tx, row=ty) of our frame
  first_ability + k (2305, 2306) the ability of champion slot k
"""

from __future__ import annotations

import numpy as np

from contracts import COLS, ROWS, Play

TILES = COLS * ROWS


def decode(action: int, hand_slots: int = 4) -> Play | None | tuple[str, int]:
    """None for the wait, a Play for a card play, ("ability", k) for a champion ability."""
    action = int(action)
    if action == 0:
        return None
    first_ability = 1 + hand_slots * TILES
    if action >= first_ability:
        return ("ability", action - first_ability)
    slot, rest = divmod(action - 1, TILES)
    ty, tx = divmod(rest, COLS)
    return Play(slot, tx, ty)


def encode(play: Play | None) -> int:
    if play is None:
        return 0
    return 1 + play.slot * TILES + play.ty * COLS + play.tx


def label(action: int, hand: list[str | None]) -> str:
    d = decode(action, len(hand))
    if d is None:
        return "wait"
    if isinstance(d, tuple):
        return f"ability{d[1]}"
    card = hand[d.slot] if d.slot < len(hand) and hand[d.slot] else f"slot{d.slot}"
    return f"{card}@{d.tx},{d.ty}"


def top_actions(probs: np.ndarray, hand: list[str | None], k: int = 5) -> list[dict]:
    order = np.argsort(-probs)[:k]
    return [{"action": label(int(a), hand), "p": round(float(probs[a]), 4)} for a in order
            if probs[a] > 0]  # fmt: skip


def top_cards(probs: np.ndarray, hand: list[str | None], k: int = 5) -> list[dict]:
    """Probability of each choice summed over tiles: wait, each slot's card."""
    slots = len(hand)
    per = probs[1 : 1 + slots * TILES].reshape(slots, TILES).sum(1)
    out = [{"action": "wait", "p": float(probs[0])}]
    out += [{"action": hand[i] or f"slot{i}", "p": float(per[i])} for i in range(slots)]
    out.sort(key=lambda d: -d["p"])
    return [{"action": d["action"], "p": round(d["p"], 4)} for d in out[:k]]


def heatmap(probs: np.ndarray, hand_slots: int = 4) -> np.ndarray:
    """(32 rows ty, 18 cols tx): play probability per tile summed over the hand slots.
    heat[ty][tx], ty 0 = our back line (draw it at the bottom)."""
    return probs[1 : 1 + hand_slots * TILES].reshape(hand_slots, ROWS, COLS).sum(0)
