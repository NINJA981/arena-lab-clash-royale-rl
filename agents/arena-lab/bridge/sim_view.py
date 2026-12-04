"""A engine seat's state as the phone's screen would show it, as a GameView (the bridge's test feed).

The screen shows our elixir after the plays we just made (the engine's king pays at the run, 1 s later,
so the screen's value is `elixir - elixir_reserved`), our hand left to right, the next card, the six
towers' hit point fractions, the clock and the units on the field. Not shown: everything else.
"""

from __future__ import annotations

import numpy as np

from contracts import GameView, Unit

TOWER_KEYS = ("own_left", "own_king", "own_right", "enemy_left", "enemy_king", "enemy_right")


def view_from_obs(o: np.ndarray, schema, vocab: list[str], costs: dict[str, int],
                  effects: bool = False) -> GameView:  # fmt: skip
    """GameView of one seat observation. `effects` also lists projectiles and area effects as units
    (a detector would have to see spells for that); otherwise characters only."""
    s, e = schema, schema.entity
    f = lambda name: s.field(o, name)  # noqa: E731

    def name(i: int):
        return vocab[int(i)] if int(i) >= 0 else None

    avail = (int(f("elixir")) - int(f("elixir_reserved"))) / 10_000
    hand = [name(i) for i in f("hand_card")]
    towers = {}
    for k in TOWER_KEYS:
        top = int(f(f"{k}_max_hp"))
        towers[k] = int(f(f"{k}_hp")) / top if top > 0 else 0.0
    units = []
    for r in s.entities(o):
        kind, rid = int(r[e["kind"]]), int(r[e["row"]])
        if rid < 0 or kind == s.kinds["tower"]:
            continue  # towers are in `towers`; a row -1 is an enemy underground (no name on screen)
        if kind != s.kinds["character"] and not effects:
            continue
        if int(r[e["side"]]) > 1:
            continue
        units.append(Unit(vocab[rid], int(r[e["side"]]), int(r[e["x"]]), int(r[e["y"]]), 1.0))
    return GameView(
        t=int(f("tick")) * 0.05,
        screen="battle" if int(f("result")) == 0 else "end",
        elixir=avail,
        hand=hand,
        next_card=name(f("next_card")),
        hand_ready=[c is not None and avail + 1e-9 >= costs.get(c, 99) for c in hand],
        towers=towers,
        clock_s=int(f("section_left_ms")) / 1000,
        units=units,
    )


def view_from_sim(vector, i: int, seat: int, costs: dict[str, int], effects: bool = False) -> GameView:
    """GameView of battle i's seat from a engine VectorBattle."""
    return view_from_obs(vector.observations[i, seat], vector.schema, vector.vocabulary, costs, effects)
