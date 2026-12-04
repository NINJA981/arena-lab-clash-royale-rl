"""Builds bridge/facts.json: what obs_from_view needs to know about cards and rows that vision does
not see, read from engine itself (tables + sim battles), so the live loop needs no JVM.

    python bridge/facts.py [--battles 48] [--steps 1400]

It holds:
- cards: card name -> cost, type (troop/building/spell), rows it places (unit/projectile/area)
- rows: entity row name -> kind, max_hp (at the sim's level), static flags (air/building/king),
  the card it comes from
- towers: max hp and positions of king and princess towers (seat frame)
- zones: card name -> {"LR": 576 0/1} the mask's landing tiles (rule 2) for an open slot of the
  card, union over the sims, keyed by whether the enemy's left/right princess tower stands
- full_bar_ms by clock section
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import numpy as np  # noqa: E402
from common import DEFAULT_DECK, FACTS, HOG26, INSTALL, TABLES, set_env  # noqa: E402

STATIC_FLAGS = ("air", "building", "king")


def table_rows(name: str) -> dict:
    return json.loads((Path(TABLES) / f"{name}.json").read_text(encoding="utf-8"))["rows"]


def main(argv=None) -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--battles", type=int, default=48)
    p.add_argument("--steps", type=int, default=1400)
    p.add_argument("--out", default=str(FACTS))
    args = p.parse_args(argv)
    set_env()
    from crforge_env import ScriptedBot, VectorBattle, random_opponent
    from crforge_env.vector import CARD_TABLES

    t0 = time.time()
    with VectorBattle(args.battles, 4, install=INSTALL, tables=TABLES) as v:
        s, names = v.schema, v.vocabulary
        ids = {n: i for i, n in enumerate(names)}
        types = {names[i]: t for i, t in v.card_types().items()}

        # Cards from the tables: cost and the rows they place.
        cards: dict[str, dict] = {}
        for table in CARD_TABLES:
            for name, row in table_rows(table).items():
                if name not in ids:
                    continue
                c = row["columns"]
                places = [
                    c.get(col) for col in ("SummonCharacter", "Projectile", "AreaEffectObject")
                ]
                cards[name] = {
                    "cost": int(c.get("ManaCost") or 0),
                    "type": types.get(name, "spell"),
                    "places": [x for x in places if isinstance(x, str) and x in ids],
                    "summon_number": int(c.get("SummonNumber") or 1),
                }
        row_card: dict[str, str] = {}
        for name, c in cards.items():
            for r in c["places"]:
                row_card.setdefault(r, name)
            row_card.setdefault(name, name)

        # Sims: scripted on both seats for half the battles, scripted vs random for the rest, the two
        # decks the team uses; collect rows and the mask's tiles per card and tower state.
        decks = [HOG26.split(","), DEFAULT_DECK.split(",")]
        deck0 = [decks[i % 2] for i in range(args.battles)]
        deck1 = [decks[(i // 2) % 2] for i in range(args.battles)]
        bots = [ScriptedBot().bind(v), ScriptedBot().bind(v)]
        rng = np.random.default_rng(0)
        v.reset([1000 + i for i in range(args.battles)], deck0, deck1)
        # the engine's own defaults for every header field vision cannot see (unused rows and the
        # like), from a fresh battle's first observation; obs_from_view overwrites the rest.
        header_template = v.observations[0, 0, : s.header_ints].tolist()
        e = s.entity
        hc = list(s.header["hand_card"])
        el, er = s.header["enemy_left_hp"][0], s.header["enemy_right_hp"][0]
        tiles = s.cols * s.rows
        zones: dict[str, dict[str, np.ndarray]] = defaultdict(dict)
        maxhp: dict[str, Counter] = defaultdict(Counter)
        kinds: dict[str, Counter] = defaultdict(Counter)
        flags: dict[str, int] = defaultdict(int)
        bars: dict[str, Counter] = defaultdict(Counter)
        play_kinds: dict[str, Counter] = defaultdict(Counter)
        towers = {}
        for step in range(args.steps):
            obs, masks = v.observations, v.masks
            for i in range(args.battles):
                for seat in (0, 1):
                    o, m = obs[i, seat], masks[i, seat]
                    key = f"{int(o[el] > 0)}{int(o[er] > 0)}"
                    plays = m[1 : s.first_ability].reshape(s.hand_slots, tiles)
                    for slot in range(s.hand_slots):
                        cid = int(o[hc[slot]])
                        if cid < 0 or not plays[slot].any():
                            continue
                        z = zones[names[cid]].setdefault(key, np.zeros(tiles, dtype=bool))
                        z |= plays[slot].astype(bool)
                    if step % 5:
                        continue
                    for c, k in zip(s.field(o, "enemy_play_card"), s.field(o, "enemy_play_kind")):
                        if c >= 0:
                            play_kinds[names[int(c)]][int(k)] += 1
                    section = (int(s.field(o, "overtime")), int(s.field(o, "section_left_ms")) // 1000)
                    bars[str(section[0])][f"{section[1]}:{int(s.field(o, 'full_bar_ms'))}"] += 1
                    for r in s.entities(o):
                        rid = int(r[e["row"]])
                        if rid < 0:
                            continue
                        n = names[rid]
                        kinds[n][int(r[e["kind"]])] += 1
                        if int(r[e["max_hp"]]) > 0:
                            maxhp[n][int(r[e["max_hp"]])] += 1
                        for f in STATIC_FLAGS:
                            flags[n] |= int(r[e["flags"]]) & s.flags[f]
                        if int(r[e["kind"]]) == s.kinds["tower"] and step == 0:
                            towers.setdefault(n, {"max_hp": int(r[e["max_hp"]]), "at": []})
                            point = [int(r[e["x"]]), int(r[e["y"]]), int(r[e["side"]])]
                            if point not in towers[n]["at"]:
                                towers[n]["at"].append(point)
            for i in range(args.battles):
                a = bots[0](obs[i, 0], masks[i, 0], rng)
                b = bots[1](obs[i, 1], masks[i, 1], rng) if i % 2 == 0 else random_opponent(
                    obs[i, 1], masks[i, 1], rng)  # fmt: skip
                v.actions[i] = (a, b)
            v.step()

        # full_bar_ms per (overtime, seconds left) is a step function; keep its breakpoints.
        def breaks(counter: Counter) -> list[list[int]]:
            pts = sorted({tuple(map(int, k.split(":"))) for k in counter})
            out, last = [], None
            for left, bar in sorted(pts, reverse=True):
                if bar != last:
                    out.append([left, bar])
                    last = bar
            return out

        rows = {}
        for n in kinds:
            rows[n] = {
                "kind": kinds[n].most_common(1)[0][0],
                "max_hp": maxhp[n].most_common(1)[0][0] if maxhp[n] else 0,
                "flags": flags[n],
                "card": row_card.get(n),
            }
        for c in cards.values():  # rows a card places that no sim showed
            for r in c["places"]:
                rows.setdefault(r, {"kind": 3 if c["type"] == "spell" else 1, "max_hp": 0,
                                    "flags": 0, "card": row_card.get(r)})  # fmt: skip
        for name, c in play_kinds.items():
            if name in cards:
                cards[name]["play_kind"] = c.most_common(1)[0][0]
        out = {
            "data_version": v.data_version,
            "level": int(v.metadata["config"]["level"]),
            "start_elixir": int(header_template[s.header["elixir"][0]]),
            "header_template": header_template,
            "cards": cards,
            "rows": rows,
            "towers": towers,
            "full_bar_ms": {k: breaks(c) for k, c in bars.items()},
            "zones": {
                card: {k: z.astype(int).tolist() for k, z in states.items()}
                for card, states in zones.items()
            },
        }
        Path(args.out).write_text(json.dumps(out), encoding="utf-8")
        print(f"wrote {args.out}: {len(cards)} cards, {len(rows)} rows, zones for "
              f"{len(zones)} cards {sorted((c, sorted(z)) for c, z in zones.items())}, "
              f"towers {towers}, bars {out['full_bar_ms']}, {time.time() - t0:.0f}s")  # fmt: skip


if __name__ == "__main__":
    main()
