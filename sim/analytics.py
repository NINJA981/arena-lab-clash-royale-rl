"""Analytics for the simulation runs: heatmaps that grow batch by batch, per-card statistics,
outcome distributions, and the datasets behind them (written to disk as the run goes)."""
from __future__ import annotations

import csv
import io
import json
import time
import zipfile
from pathlib import Path

import numpy as np

GRIDS = ("deploy_blue", "deploy_red", "presence_blue", "presence_red")
TIMELINE_BIN_S = 5
TIMELINE_BINS = 60          # 0..300 s of match time
DURATION_BIN_S = 10
MAX_SNAPSHOTS = 160

PLAY_COLS = ["batch", "battle", "seed", "side", "card", "card_type", "col", "row", "own_row", "time_s", "cost",
             "elixir_before"]
BATTLE_COLS = ["batch", "battle", "seed", "outcome", "crowns_blue", "crowns_red", "duration_s", "overtime",
               "plays_blue", "plays_red", "elixir_blue", "elixir_red", "deck_blue", "deck_red"]

README = """Arena Lab simulation dataset (local battle simulator)

battles.csv   one row per finished battle (refused battles are left out)
              outcome: blue | red | draw; duration in seconds of match time; elixir = elixir spent on plays
plays.csv     one row per card played
              col,row: tile in blue's frame (col 0 = left, row 0 = blue's back line, 18 x 32 tiles)
              own_row: the row in the player's own frame (0 = their own back line)
cards.csv     per card: plays by each side, battles it was in a deck, win rate when in the deck
heatmaps.json cumulative 32 x 18 grids (row 0 = blue's back line):
              deploy_*   = card plays per tile; presence_* = unit-seconds per tile (sampled once per second)
snapshots.json the same grids after every batch, to show how the heatmaps grow
metadata.json data version, tables hash and settings the battles were played with
"""


class Analytics:
    def __init__(self, rows: int, cols: int, root: Path, meta: dict):
        self.rows, self.cols, self.root, self.meta = rows, cols, Path(root), meta
        self._files = {}
        self.reset()

    # ------------------------------------------------------------------ lifecycle
    def reset(self):
        for f in self._files.values():
            f.close()
        self.dir = self.root / time.strftime("%Y%m%d-%H%M%S")
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "metadata.json").write_text(json.dumps({**self.meta, "started": time.strftime("%Y-%m-%d %H:%M:%S")}, indent=2))
        (self.dir / "README.txt").write_text(README)
        self.heat = {k: np.zeros((self.rows, self.cols), np.int64) for k in GRIDS}
        self.snaps: list[dict] = []
        self.cards: dict[str, dict] = {}
        self.timeline = np.zeros((2, TIMELINE_BINS), np.int64)
        self.battles: list[dict] = []
        self.n_plays = 0
        self._files = {n: open(self.dir / f"{n}.csv", "w", newline="", encoding="utf-8") for n in ("plays", "battles")}
        self._writers = {"plays": csv.writer(self._files["plays"]), "battles": csv.writer(self._files["battles"])}
        self._writers["plays"].writerow(PLAY_COLS)
        self._writers["battles"].writerow(BATTLE_COLS)

    def _card(self, name: str, ctype: str) -> dict:
        c = self.cards.get(name)
        if c is None:
            c = self.cards[name] = {"card": name, "type": ctype, "plays_blue": 0, "plays_red": 0, "decks": 0,
                                    "wins": 0, "sum_own_row": 0, "elixir": 0}
        return c

    # ------------------------------------------------------------------ recording
    def play(self, batch, battle, seed, side, card, ctype, col, row, own_row, tick, cost, elixir):
        self.heat["deploy_red" if side else "deploy_blue"][row, col] += 1
        t = tick * 50 / 1000
        self.timeline[side, min(TIMELINE_BINS - 1, int(t // TIMELINE_BIN_S))] += 1
        c = self._card(card, ctype)
        c["plays_red" if side else "plays_blue"] += 1
        c["sum_own_row"] += own_row
        c["elixir"] += cost
        self.n_plays += 1
        self._writers["plays"].writerow([batch, battle, seed, "red" if side else "blue", card, ctype, col, row, own_row,
                                         round(t, 2), cost, elixir])

    def presence(self, side: np.ndarray, x: np.ndarray, y: np.ndarray, tile_units: int):
        c = np.clip(x // tile_units, 0, self.cols - 1)
        r = np.clip(y // tile_units, 0, self.rows - 1)
        for s, key in ((0, "presence_blue"), (1, "presence_red")):
            m = side == s
            if m.any():
                np.add.at(self.heat[key], (r[m], c[m]), 1)

    def finish(self, row: dict, card_types: dict):
        self.battles.append(row)
        self._writers["battles"].writerow([row[k] if not isinstance(row[k], list) else " ".join(row[k]) for k in BATTLE_COLS])
        for side, deck in (("blue", row["deck_blue"]), ("red", row["deck_red"])):
            for name in deck:
                c = self._card(name, card_types.get(name, "troop"))
                c["decks"] += 1
                c["wins"] += row["outcome"] == side

    def snapshot(self, batch: int):
        """End of a batch: keep a copy of every grid, so the growth can be replayed."""
        self.snaps.append({"batch": batch, "battles": len(self.battles), "plays": self.n_plays,
                           **{k: self.heat[k].copy() for k in GRIDS}})
        if len(self.snaps) > MAX_SNAPSHOTS:  # thin the middle, keep the first and the latest
            self.snaps = self.snaps[:1] + self.snaps[1:-1:2] + self.snaps[-1:]
        self.flush()

    def flush(self):
        for f in self._files.values():
            f.flush()
        (self.dir / "heatmaps.json").write_text(json.dumps(self._heat_json()))
        (self.dir / "snapshots.json").write_text(json.dumps(self.snapshots_json(), separators=(",", ":")))
        (self.dir / "cards.csv").write_text(self._cards_csv(), encoding="utf-8")
        np.savez_compressed(self.dir / "heatmaps.npz", **self.heat)

    # ------------------------------------------------------------------ reading
    def _heat_json(self) -> dict:
        return {"rows": self.rows, "cols": self.cols, "row0": "blue back line",
                **{k: self.heat[k].tolist() for k in GRIDS}}

    def card_rows(self) -> list[dict]:
        out = []
        for c in self.cards.values():
            plays = c["plays_blue"] + c["plays_red"]
            out.append({**c, "plays": plays, "win_rate": round(c["wins"] / c["decks"], 4) if c["decks"] else None,
                        "avg_own_row": round(c["sum_own_row"] / plays, 2) if plays else None,
                        "avg_cost": round(c["elixir"] / plays, 2) if plays else None})
        return sorted(out, key=lambda r: (-r["plays"], r["card"]))

    def _cards_csv(self) -> str:
        buf = io.StringIO()
        cols = ["card", "type", "plays", "plays_blue", "plays_red", "decks", "wins", "win_rate", "avg_own_row", "avg_cost"]
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(cols)
        for r in self.card_rows():
            w.writerow([r[k] for k in cols])
        return buf.getvalue()

    def summary(self, pretty) -> dict:
        b = self.battles
        n = len(b)
        mins = sum(r["duration_s"] for r in b) / 60 or 1
        per_batch: dict[int, dict] = {}
        for r in b:
            d = per_batch.setdefault(r["batch"], {"batch": r["batch"], "blue": 0, "red": 0, "draw": 0})
            d[r["outcome"]] += 1
        dur = np.array([r["duration_s"] for r in b]) if n else np.zeros(0)
        top = int(max(300, (dur.max() // DURATION_BIN_S + 1) * DURATION_BIN_S)) if n else 300
        hist = np.histogram(dur, bins=np.arange(0, top + DURATION_BIN_S, DURATION_BIN_S))[0].tolist() if n else []
        crowns = [[sum(1 for r in b if r["crowns_blue"] == k) for k in range(4)],
                  [sum(1 for r in b if r["crowns_red"] == k) for k in range(4)]]
        cards = self.card_rows()
        for c in cards:
            c["name"] = pretty(c["card"])
        return {
            "kpis": {
                "battles": n, "plays": self.n_plays,
                "avg_duration": round(float(dur.mean()), 1) if n else None,
                "plays_per_battle": [round(sum(r["plays_blue"] for r in b) / n, 1), round(sum(r["plays_red"] for r in b) / n, 1)] if n else None,
                "elixir_per_min": [round(sum(r["elixir_blue"] for r in b) / mins, 2), round(sum(r["elixir_red"] for r in b) / mins, 2)] if n else None,
                "overtime_rate": round(sum(r["overtime"] for r in b) / n, 3) if n else None,
                "three_crown_rate": round(sum(1 for r in b if max(r["crowns_blue"], r["crowns_red"]) == 3) / n, 3) if n else None,
            },
            "heat": {k: self.heat[k].ravel().tolist() for k in GRIDS},
            "per_batch": [per_batch[k] for k in sorted(per_batch)][-40:],
            "duration": {"bin_s": DURATION_BIN_S, "counts": hist},
            "crowns": crowns,
            "timeline": {"bin_s": TIMELINE_BIN_S, "plays": (self.timeline / max(n, 1)).round(3).tolist()},
            "cards": cards,
            "snapshots": len(self.snaps),
            "files": self.files(),
            "dir": str(self.dir),
        }

    def snapshots_json(self) -> list[dict]:
        return [{"batch": s["batch"], "battles": s["battles"], "plays": s["plays"],
                 **{k: s[k].ravel().tolist() for k in GRIDS}} for s in self.snaps]

    def files(self) -> list[dict]:
        out = []
        for name, rows, desc in (
            ("battles.csv", len(self.battles), "One row per battle: outcome, crowns, duration, elixir, both decks"),
            ("plays.csv", self.n_plays, "Every card played: side, card, tile, match time, cost, elixir before"),
            ("cards.csv", len(self.cards), "Per card: plays by side, decks, win rate in deck, depth, cost"),
            ("heatmaps.json", 4, "Cumulative 32×18 grids: deployments and unit presence per side"),
            ("snapshots.json", len(self.snaps), "The grids after every batch: the growth of each heatmap"),
        ):
            p = self.dir / name
            out.append({"name": name, "rows": rows, "desc": desc, "bytes": p.stat().st_size if p.exists() else None})
        return out

    def export(self, name: str) -> tuple[bytes, str] | None:
        self.flush()
        if name in ("battles.csv", "plays.csv"):
            return (self.dir / name).read_bytes(), "text/csv; charset=utf-8"
        if name == "cards.csv":
            return self._cards_csv().encode(), "text/csv; charset=utf-8"
        if name == "heatmaps.json":
            return json.dumps(self._heat_json()).encode(), "application/json"
        if name == "snapshots.json":
            return json.dumps(self.snapshots_json()).encode(), "application/json"
        if name == "dataset.zip":
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                for f in ("battles.csv", "plays.csv", "metadata.json", "README.txt"):
                    z.write(self.dir / f, f)
                z.writestr("cards.csv", self._cards_csv())
                z.writestr("heatmaps.json", json.dumps(self._heat_json()))
                z.writestr("snapshots.json", json.dumps(self.snapshots_json()))
            return buf.getvalue(), "application/zip"
        return None
