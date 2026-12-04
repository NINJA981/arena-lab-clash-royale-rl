"""GameView -> engine v4 seat observation and mask.

    obs, mask = obs_from_view(view, schema, vocab)                 # one frame, no memory
    builder = ObsBuilder(schema, vocab, deck=...)                  # the live loop keeps one
    obs, mask = builder.build(view); builder.note_play(play, t)   # and tells it our plays

A GameView is one frame; several observation fields are about the past (a unit's move, our plays
waiting to run, the enemy's cards seen and elixir spent, overtime). `ObsBuilder` keeps that memory
across frames. Every field vision cannot see takes the engine's own default for it (the header of a
fresh battle, in facts.json) or the value listed in README.md.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from common import load_facts
from contracts import COLS, ROWS, TILE_UNITS, GameView, Play

PLAY_DELAY_S = 1.0  # a play is pending 20 ticks after it is given, and runs on the next tick
RUN_DELAY_S = 1.05
TICK_S = 0.05
DECISION_S = 0.25  # 5 ticks: the move (dx, dy) is per decision
REGULATION_MS, OVERTIME_MS = 180_000, 120_000
PLAY_OPEN_TICKS = 90
DEPLOY_S = 0.75  # a fresh unit reads "deploying" this long after it is first seen (1 s deploy)
MATCH_UNITS = 3000  # a unit moves less than this between two frames
ATTACK_UNITS = 6500  # a still unit this close to an opposing one reads "attacking" (a guess)
TOWER_UNITS = 7500  # a tower with an opposing character this close reads "attacking"


@dataclass
class _Pending:
    slot: int
    card: str
    tx: int
    ty: int
    t: float


@dataclass
class _Track:
    id: int
    card: str
    side: int
    x: int
    y: int
    first_t: float
    dx: int = 0
    dy: int = 0


@dataclass
class _EnemyPlay:
    card: str
    t: float
    x: int
    y: int
    kind: int


@dataclass
class Memory:
    last_t: float | None = None
    last_clock: float | None = None
    overtime: bool = False
    start_t: float | None = None
    pending: list[_Pending] = field(default_factory=list)
    tracks: list[_Track] = field(default_factory=list)
    next_id: int = 6
    enemy_seen: list[str] = field(default_factory=list)
    enemy_plays: list[_EnemyPlay] = field(default_factory=list)
    enemy_elixir: float | None = None
    played: list[str] = field(default_factory=list)
    refill_end: float = -1e9  # when the hand's refill cooldown runs out (view.t clock)
    steps: int = 0


class ObsBuilder:
    """Builds engine v4 observations from GameViews, keeping the memory a seat's view needs."""

    def __init__(self, schema, vocab: list[str], deck: list[str] | str | None = None,
                 facts: dict | None = None, assume_full_hp: bool = True):  # fmt: skip
        self.s, self.vocab = schema, vocab
        self.ids = {n: i for i, n in enumerate(vocab)}
        self.f = facts or load_facts()
        if isinstance(deck, str):
            deck = deck.split(",")
        self.deck = list(deck) if deck else []
        self.assume_full_hp = assume_full_hp
        self.template = np.asarray(self.f["header_template"], dtype=np.int32)
        self.tiles = schema.cols * schema.rows
        self.zones = {
            c: {k: np.asarray(z, dtype=bool) for k, z in d.items()}
            for c, d in self.f["zones"].items()
        }
        self.reset()

    def reset(self) -> None:
        self.m = Memory()

    # -- what the bridge did ------------------------------------------------------------------

    def note_play(self, play: Play, card: str, t: float) -> None:
        """Record a play we sent at time t (view.t clock): it waits 1 s before it runs, as in
        engine, holding its slot and its elixir."""
        self.m.pending.append(_Pending(play.slot, card, play.tx, play.ty, t))
        self.m.played.append(card)

    # -- helpers ------------------------------------------------------------------------------

    def id(self, name: str | None) -> int:
        if name is None:
            return -1
        return self.ids.get(name, -1)

    def cost(self, card: str | None) -> int:
        if card is None:
            return 0
        c = self.f["cards"].get(card)
        return int(c["cost"]) if c else 0

    def row_facts(self, name: str) -> dict:
        return self.f["rows"].get(name) or {"kind": 1, "max_hp": 0, "flags": 0, "card": name}

    def full_bar_ms(self, overtime: bool, left_ms: int) -> int:
        bars = self.f["full_bar_ms"]["1" if overtime else "0"]
        bar = bars[0][1]
        for left_s, b in bars[1:]:
            if left_ms < (left_s + 1) * 1000:
                bar = b
        return int(bar)

    # -- the clock ----------------------------------------------------------------------------

    def _clock(self, view: GameView) -> tuple[int, int, bool]:
        """(time_ms, section_left_ms, overtime) from the clock, or from elapsed time without it."""
        m = self.m
        if m.start_t is None:
            m.start_t = view.t
        if view.clock_s is None:
            elapsed = int(round((view.t - m.start_t) * 1000))
            if elapsed >= REGULATION_MS:
                m.overtime = True
            left = REGULATION_MS - elapsed if not m.overtime else REGULATION_MS + OVERTIME_MS - elapsed
            left = max(left, 0)
        else:
            left = int(round(view.clock_s * 1000))
            if m.last_clock is not None and m.last_clock < 10.0 and view.clock_s > m.last_clock + 30:
                m.overtime = True  # the clock restarted: overtime
            m.last_clock = view.clock_s
        time_ms = (REGULATION_MS + OVERTIME_MS - left) if m.overtime else (REGULATION_MS - left)
        return max(time_ms, 0), left, m.overtime

    # -- units: tracks, moves, enemy plays ----------------------------------------------------

    def _track(self, view: GameView, dt: float) -> list[_Track]:
        m, scale = self.m, (DECISION_S / dt if dt > 0 else 1.0)
        old = list(m.tracks)
        out: list[_Track] = []
        new_enemy: dict[str, list] = {}
        for u in sorted(view.units, key=lambda u: (u.side, u.card, u.x, u.y)):
            best, bd = None, MATCH_UNITS**2
            for i, tr in enumerate(old):
                if tr is None or tr.card != u.card or tr.side != u.side:
                    continue
                d = (tr.x - u.x) ** 2 + (tr.y - u.y) ** 2
                if d <= bd:
                    best, bd = i, d
            if best is not None:
                tr = old[best]
                old[best] = None
                out.append(_Track(tr.id, u.card, u.side, u.x, u.y, tr.first_t,
                                  int(round((u.x - tr.x) * scale)), int(round((u.y - tr.y) * scale))))  # fmt: skip
            else:
                out.append(_Track(m.next_id, u.card, u.side, u.x, u.y, view.t))
                m.next_id += 1
                if u.side == 1:
                    card = self.row_facts(u.card).get("card") or u.card
                    new_enemy.setdefault(card, []).append(u)
        # New enemy units of one card in one frame are one play (Skeletons place three).
        for card, units in new_enemy.items():
            if card not in self.f["cards"]:
                continue
            u = units[0]
            c = self.f["cards"][card]
            kind = c.get("play_kind") or {"troop": 1, "building": 1}.get(c["type"], 3)
            # Plays run on a decision's first tick: it ran right after the previous frame.
            ran = view.t - dt if dt > 0 else view.t - TICK_S
            m.enemy_plays.insert(0, _EnemyPlay(card, ran, u.x, u.y, kind))
            if card not in m.enemy_seen:
                m.enemy_seen.append(card)
            if m.enemy_elixir is not None:
                m.enemy_elixir = max(0.0, m.enemy_elixir - self.cost(card) * 10_000)
        del m.enemy_plays[self.s.enemy_play_rows:]
        m.tracks = out
        return out

    # -- the observation ----------------------------------------------------------------------

    def build(self, view: GameView) -> tuple[np.ndarray, np.ndarray]:
        s, m = self.s, self.m
        H = s.header
        obs = np.zeros(s.seat_ints, dtype=np.int32)
        obs[: s.header_ints] = self.template

        def put(name: str, values) -> None:
            idx = H[name]
            if np.ndim(values) == 0:
                obs[idx[0]] = int(values)
            else:
                vals = list(values)[: len(idx)]
                obs[list(idx[: len(vals)])] = vals

        dt = 0.0 if m.last_t is None else view.t - m.last_t
        time_ms, left_ms, overtime = self._clock(view)
        tick = 0 if time_ms == 0 else time_ms // 50 + 1
        bar = self.full_bar_ms(overtime, left_ms)
        self._left_ms = left_ms

        # The enemy's elixir as a player counts it: the same regeneration as ours (from the
        # clock), less the cost of every enemy play seen (the units tracked here).
        if m.enemy_elixir is None:
            m.enemy_elixir = float(self.f["start_elixir"])
        elif dt > 0:
            per_tick = (10 * 500_000) // bar
            m.enemy_elixir = min(100_000.0, m.enemy_elixir + per_tick * round(dt / TICK_S))
        tracks = self._track(view, dt)

        # Our plays still waiting to run (1 s): they hold their slot and their elixir. A play that
        # ran refills its slot when the refill cooldown is out, and restarts the cooldown (1 s in
        # the first 120 s of battle, 0.5 s to 240 s, 0.35 s after).
        for p in [p for p in m.pending if view.t - p.t > PLAY_DELAY_S + 1e-6]:
            run = p.t + RUN_DELAY_S
            fill = max(run, m.refill_end)
            at_ms = time_ms - (view.t - fill) * 1000
            m.refill_end = fill + (1.0 if at_ms < 120_000 else 0.5 if at_ms < 240_000 else 0.35)
        m.pending = [p for p in m.pending if view.t - p.t <= PLAY_DELAY_S + 1e-6]
        reserved = sum(self.cost(p.card) for p in m.pending)
        hand = list(view.hand) + [None] * (s.hand_slots - len(view.hand))
        pending_slot = [0] * s.hand_slots
        for p in m.pending:
            pending_slot[p.slot] = 1
            hand[p.slot] = p.card  # engine keeps the played card in its slot until the run

        # Elixir: the screen shows what is left after our waiting plays; the engine's `elixir` is the
        # king's, which pays at the run, with the waiting plays' cost in `elixir_reserved`.
        elixir = int(round(view.elixir * 10_000)) + reserved * 10_000
        put("tick", tick)
        put("episode_step", m.steps)
        put("seat", 0)
        put("result", 0)
        put("elixir", min(elixir, 100_000))
        put("elixir_reserved", reserved * 10_000)
        tw = view.towers
        put("crowns", sum(tw.get(f"enemy_{k}", 1.0) <= 0 for k in ("left", "right"))
            if tw.get("enemy_king", 1.0) > 0 else 3)  # fmt: skip
        put("crowns_enemy", sum(tw.get(f"own_{k}", 1.0) <= 0 for k in ("left", "right"))
            if tw.get("own_king", 1.0) > 0 else 3)  # fmt: skip
        put("hand_refill_ms", max(0, int(round((m.refill_end - view.t) * 1000))))
        put("hand_card", [self.id(c) for c in hand])
        put("hand_cost", [self.cost(c) for c in hand])
        put("hand_pending", pending_slot)
        put("next_card", self.id(view.next_card))
        if self.deck:
            put("deck", [self.id(c) for c in self.deck])
        put("enemy_seen", [self.id(c) for c in m.enemy_seen] + [-1] * 8)
        kings = self.f["towers"]["KingTower"]["max_hp"]
        princess = self.f["towers"]["PrincessTower"]["max_hp"]
        for key in ("own_king", "own_left", "own_right", "enemy_king", "enemy_left", "enemy_right"):
            top = kings if key.endswith("king") else princess
            frac = min(max(float(tw.get(key, 1.0)), 0.0), 1.0)
            put(f"{key}_hp", int(round(frac * top)))
            put(f"{key}_max_hp", top)
        put("time_ms", time_ms)
        put("section", int(overtime))
        put("section_type", int(overtime))
        put("section_left_ms", left_ms)
        put("full_bar_ms", bar)
        put("overtime", int(overtime))
        put("play_open_in_ticks", max(0, PLAY_OPEN_TICKS - tick))
        put("pending_count", len(m.pending))
        rows = s.pending_rows
        cards, xs, ys, ticks = [-1] * rows, [0] * rows, [0] * rows, [0] * rows
        for i, p in enumerate(m.pending[:rows]):
            cards[i] = self.id(p.card)
            xs[i], ys[i] = p.tx * TILE_UNITS + TILE_UNITS // 2, p.ty * TILE_UNITS + TILE_UNITS // 2
            ticks[i] = max(0, int(round((PLAY_DELAY_S - (view.t - p.t)) / TICK_S)))
        put("pending_card", cards)
        put("pending_x", xs)
        put("pending_y", ys)
        put("pending_ticks", ticks)
        put("deck_level", [int(self.f["level"])] * 8)
        queue = self._queue(hand, view.next_card)
        put("queue", [self.id(c) for c in queue] + [-1] * 4)

        put("enemy_elixir", int(round(m.enemy_elixir)))
        put("enemy_play_count", min(len(m.enemy_plays), 10**6))
        self._enemy_play_rows(put, view.t)

        n = self._entities(obs, view, tracks)
        put("entity_count", n)
        m.last_t, m.steps = view.t, m.steps + 1
        return obs, self.mask(view, hand, pending_slot, reserved, tick)

    def _queue(self, hand, next_card) -> list[str]:
        if not self.deck:
            return [next_card] if next_card else []
        out = [next_card] if next_card else []
        # Cards out of the hand come back in the order they were played.
        for c in self.m.played:
            if c in out:
                out.remove(c)
            if c not in hand and c in self.deck:
                out.append(c)
        return out[:4]

    def _enemy_play_rows(self, put, t: float) -> None:
        s = self.s
        rows = s.enemy_play_rows
        cols = {k: list(self.template[list(s.header[k])]) for k in (
            "enemy_play_card", "enemy_play_cast", "enemy_play_form", "enemy_play_ticks",
            "enemy_play_x", "enemy_play_y", "enemy_play_kind", "enemy_play_flags",
            "enemy_play_point_ticks")}  # fmt: skip
        for i, p in enumerate(self.m.enemy_plays[:rows]):
            ticks = max(1, int(round((t - p.t) / TICK_S)))
            cid = self.id(p.card)
            cols["enemy_play_card"][i] = cols["enemy_play_cast"][i] = cid
            cols["enemy_play_form"][i] = 0
            cols["enemy_play_ticks"][i] = ticks
            cols["enemy_play_x"][i], cols["enemy_play_y"][i] = p.x, p.y
            cols["enemy_play_kind"][i] = p.kind
            cols["enemy_play_flags"][i] = self.s.play_flags["card_shown"] | self.s.play_flags["point_shown"]
            cols["enemy_play_point_ticks"][i] = ticks
        for k, vals in cols.items():
            put(k, vals)

    def _entities(self, obs: np.ndarray, view: GameView, tracks: list[_Track]) -> int:
        s, e, F = self.s, self.s.entity, self.s.flags
        level = int(self.f["level"])
        rows: list[np.ndarray] = []

        def row(**kv) -> None:
            r = np.zeros(s.entity_ints, dtype=np.int32)
            r[e["target"]] = -1
            for b in range(s.buff_slots):
                r[e[f"buff_{b}"]] = -1
            r[e["ability_ticks"]] = -1
            r[e["level"]] = level
            for k, v in kv.items():
                r[e[k]] = int(v)
            rows.append(r)

        # A unit standing still near an opposing character or tower is read as attacking.
        chars = [(tr.side, tr.x, tr.y) for tr in tracks if self.row_facts(tr.card)["kind"] == 1]
        tower_at = [(p[2], p[0], p[1]) for t in self.f["towers"].values() for p in t["at"]]

        def near(side: int, x: int, y: int, reach: int, towers_too: bool = True) -> bool:
            pts = chars + (tower_at if towers_too else [])
            return any(s_ != side and (x - px) ** 2 + (y - py) ** 2 <= reach**2
                       for s_, px, py in pts)  # fmt: skip

        # Towers, as engine lists them: own king, own princess towers, enemy king, enemy princess.
        tw = view.towers
        towers = self.f["towers"]
        any_down = {0: False, 1: False}
        for side, owner in ((0, "own"), (1, "enemy")):
            any_down[side] = any(tw.get(f"{owner}_{k}", 1.0) <= 0 for k in ("left", "right"))
        tower_id = 0
        for side, owner in ((0, "own"), (1, "enemy")):
            for name, key, x in (("KingTower", "king", None), ("PrincessTower", "right", 14500),
                                 ("PrincessTower", "left", 3500)):  # fmt: skip
                frac = min(max(float(tw.get(f"{owner}_{key}", 1.0)), 0.0), 1.0)
                top = towers[name]["max_hp"]
                at = [p for p in towers[name]["at"] if p[2] == side and (x is None or p[0] == x)][0]
                hp = int(round(frac * top))
                tower_id += 1
                if hp <= 0:
                    continue  # a fallen tower: engine lists it a short while, vision cannot tell
                flags = F["alive"] | F["building"]
                if key == "king":
                    flags |= F["king"]
                    hurt = frac < 1.0
                    if any_down[side] or hurt or self.m.steps == 0:
                        flags |= F["awake"]
                else:
                    flags |= F["awake"]
                row(id=tower_id - 1, kind=s.kinds["tower"], side=side, row=self.id(name), x=at[0],
                    y=at[1], hp=hp, max_hp=top, flags=flags, speed_percent=100,
                    state=2 if (flags & F["awake"]) and near(side, at[0], at[1], TOWER_UNITS, False) else 0,
                    hit_speed_percent=100)  # fmt: skip

        # Units seen: characters first, then projectiles and area effects (the engine's order).
        order = sorted(tracks, key=lambda tr: (self.row_facts(tr.card)["kind"] > 2, tr.id))
        for tr in order:
            rf = self.row_facts(tr.card)
            kind = int(rf.get("kind", 1))
            top = int(rf.get("max_hp", 0))
            if kind in (1, 2):
                age = view.t - tr.first_t
                moving = tr.dx != 0 or tr.dy != 0
                state = 4 if age < DEPLOY_S - 1e-6 else (1 if moving else
                         (2 if near(tr.side, tr.x, tr.y, ATTACK_UNITS) else 0))  # fmt: skip
                hp = top if (self.assume_full_hp or tr.side == 0) else s.unknown
                row(id=tr.id, kind=kind, side=tr.side, row=self.id(tr.card), x=tr.x, y=tr.y, hp=hp,
                    max_hp=top, state=state, flags=F["alive"] | int(rf.get("flags", 0)),
                    dx=tr.dx, dy=tr.dy, speed_percent=100, hit_speed_percent=100)  # fmt: skip
            else:
                row(id=tr.id, kind=kind, side=tr.side, row=self.id(tr.card), x=tr.x, y=tr.y,
                    state=s.no_state, flags=F["alive"], dx=tr.dx, dy=tr.dy)  # fmt: skip
        n = min(len(rows), s.max_entities)
        if n:
            block = np.stack(rows[:n]).reshape(-1)
            obs[s.header_ints : s.header_ints + block.size] = block
        obs[s.header["entity_overflow"][0]] = len(rows) - n
        return n

    # -- the mask -----------------------------------------------------------------------------

    def zone(self, card: str, view: GameView) -> np.ndarray:
        """The tiles a card lands on (the engine's mask rule 2), by which enemy princess towers stand."""
        key = f"{int(view.towers.get('enemy_left', 1.0) > 0)}{int(view.towers.get('enemy_right', 1.0) > 0)}"
        z = self.zones.get(card)
        if z:
            if key in z:
                return z[key]
            near = [z[k] for k in z if sum(a != b for a, b in zip(k, key)) == 1]
            if near:
                return np.logical_or.reduce(near)
            return next(iter(z.values()))
        # A card no sim played: its own half for troops and buildings, everywhere for spells.
        t = np.zeros((ROWS, COLS), dtype=bool)
        kind = self.f["cards"].get(card, {}).get("type", "troop")
        if kind == "spell":
            t[:] = True
        else:
            t[:15] = True
        return t.reshape(-1)

    def mask(self, view: GameView, hand, pending_slot, reserved: int, tick: int) -> np.ndarray:
        s = self.s
        mask = np.zeros(s.actions, dtype=bool)
        mask[0] = True  # the wait is always open
        if view.screen != "battle" or tick < PLAY_OPEN_TICKS:
            return mask
        if self._left_ms <= 0:
            return mask  # the clock ran out: the match is over or the tiebreaker decides
        if view.towers.get("own_king", 1.0) <= 0 or view.towers.get("enemy_king", 1.0) <= 0:
            return mask  # a king fell: the match is over (engine refuses KING_DEAD/MATCH_OVER)
        ready = list(view.hand_ready) + [True] * s.hand_slots
        for slot in range(s.hand_slots):
            card = hand[slot]
            if card is None or pending_slot[slot] or self.id(card) < 0:
                continue
            if view.elixir + 1e-6 < self.cost(card) or not ready[slot]:
                continue
            start = 1 + slot * self.tiles
            z = self.zone(card, view)
            if self.f["cards"].get(card, {}).get("type") != "spell":
                z = z & ~self._footprints(view, self.f["cards"].get(card, {}).get("type") == "building")
            mask[start : start + self.tiles] = z
        return mask

    def _footprints(self, view: GameView, building: bool = False) -> np.ndarray:
        """Tiles a troop or building cannot land on: under our standing princess towers (the
        zones are a union over sims, some with those towers down) and under buildings seen."""
        closed = np.zeros((ROWS, COLS), dtype=bool)
        centres = [(x, y) for name, key, x, y in (("own_left", None, 3500, 6500),
                                                   ("own_right", None, 14500, 6500))
                   if view.towers.get(name, 1.0) > 0]  # fmt: skip
        for tr in self.m.tracks:
            if self.row_facts(tr.card).get("flags", 0) & self.s.flags["building"]:
                centres.append((tr.x, tr.y))
        cx = np.arange(COLS) * TILE_UNITS + TILE_UNITS // 2
        cy = np.arange(ROWS) * TILE_UNITS + TILE_UNITS // 2
        for x, y in centres:
            reach = 2000 if building else 1000  # a building card has its own footprint too
            closed |= (np.abs(cy[:, None] - y) <= reach) & (np.abs(cx[None, :] - x) <= reach)
        return closed.reshape(-1)


def obs_from_view(view: GameView, schema, vocab: list[str], deck=None, facts=None,
                  builder: ObsBuilder | None = None) -> tuple[np.ndarray, np.ndarray]:  # fmt: skip
    """(np.int32[seat_ints], np.bool_[actions]) for one GameView. Pass the same `builder` every
    frame to keep the memory (moves, waiting plays, enemy cards seen, overtime)."""
    builder = builder or ObsBuilder(schema, vocab, deck=deck, facts=facts)
    return builder.build(view)
