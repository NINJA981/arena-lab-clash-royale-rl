"""Compact Clash-Royale-like simulator (18x32 arena, elixir, 8-card cycle, towers).

Ally = bottom (y large), enemy = top (y small). All observations are from the
ally point of view. Pure numpy/python, no external game assets.
"""
import random
from dataclasses import dataclass

import numpy as np

W, H = 18, 32
RIVER_Y = (15, 16)
BRIDGES = (3.5, 14.5)
DT = 0.25                 # sim tick (s)
TICKS_PER_STEP = 2        # agent acts every 0.5 s
MATCH_SECONDS = 120.0
DOUBLE_ELIXIR_AT = 80.0
N_CARDS = 8
N_CH = 7

# name, cost, count, hp, dps, range, speed(tiles/s), buildings_only, spell
CARDS = [
    ("knight",    3, 1, 140, 16, 1.2, 1.5, False, False),
    ("archers",   3, 2,  30,  8, 5.0, 1.5, False, False),
    ("giant",     5, 1, 330, 14, 1.2, 1.0, True,  False),
    ("minipekka", 4, 1, 120, 42, 1.2, 1.8, False, False),
    ("musketeer", 4, 1,  70, 20, 6.0, 1.5, False, False),
    ("minions",   3, 3,  25, 10, 1.6, 2.0, False, False),
    ("skeletons", 2, 6,   6,  5, 1.0, 2.0, False, False),
    ("fireball",  4, 1,   0, 70, 2.5, 0.0, False, True),   # dps field = dmg
]
CARD_NAMES = [c[0] for c in CARDS]
CARD_COST = np.array([c[1] for c in CARDS], dtype=np.float32)
IS_SPELL = np.array([c[8] for c in CARDS], dtype=bool)

PRINCESS_HP, KING_HP = 400.0, 700.0
TOWER_RANGE, TOWER_DPS = 7.0, 30.0
TOWER_RADIUS = 1.5
TOTAL_TOWER_HP = 2 * (2 * PRINCESS_HP + KING_HP)


def valid_tile_mask(card: int) -> np.ndarray:
    """(H, W) bool: where this card may be played (ally side)."""
    m = np.zeros((H, W), dtype=bool)
    if IS_SPELL[card]:
        m[:, :] = True
    else:
        m[17:, :] = True
    return m


@dataclass
class Unit:
    team: int      # 0 ally, 1 enemy
    card: int
    x: float
    y: float
    hp: float
    maxhp: float
    dps: float
    rng: float
    speed: float
    bonly: bool


@dataclass
class Tower:
    team: int
    x: float
    y: float
    hp: float
    maxhp: float
    king: bool

    @property
    def alive(self):
        return self.hp > 0


class Player:
    def __init__(self, rng: random.Random):
        order = list(range(N_CARDS))
        rng.shuffle(order)
        self.hand = order[:4]
        self.queue = order[4:]
        self.elixir = 5.0

    def play(self, slot: int):
        card = self.hand[slot]
        self.hand[slot] = self.queue.pop(0)
        self.queue.append(card)
        self.elixir -= CARD_COST[card]
        return card


class ClashSim:
    def __init__(self, seed: int | None = None):
        self.rng = random.Random(seed)
        self.reset()

    # ---------------------------------------------------------------- setup
    def reset(self):
        self.t = 0.0
        self.units: list[Unit] = []
        self.players = [Player(self.rng), Player(self.rng)]
        self.towers = [
            Tower(0, 3.5, 25.5, PRINCESS_HP, PRINCESS_HP, False),
            Tower(0, 14.5, 25.5, PRINCESS_HP, PRINCESS_HP, False),
            Tower(0, 9.0, 29.5, KING_HP, KING_HP, True),
            Tower(1, 3.5, 6.5, PRINCESS_HP, PRINCESS_HP, False),
            Tower(1, 14.5, 6.5, PRINCESS_HP, PRINCESS_HP, False),
            Tower(1, 9.0, 2.5, KING_HP, KING_HP, True),
        ]
        self.done = False
        self.winner = None  # 0 ally, 1 enemy, -1 draw
        return self

    # --------------------------------------------------------------- helpers
    def tower_hp(self, team: int) -> float:
        return sum(max(t.hp, 0.0) for t in self.towers if t.team == team)

    def crowns(self, team: int) -> int:
        """Crowns earned by `team` (towers of the other side destroyed)."""
        enemy = [t for t in self.towers if t.team != team]
        c = sum(1 for t in enemy if (not t.alive) and not t.king)
        if any((not t.alive) and t.king for t in enemy):
            c = 3
        return c

    def elixir_rate(self) -> float:
        return 1 / (1.4 if self.t >= DOUBLE_ELIXIR_AT else 2.8)

    def can_play(self, team: int, slot: int) -> bool:
        p = self.players[team]
        return CARD_COST[p.hand[slot]] <= p.elixir + 1e-6

    # ----------------------------------------------------------------- play
    def play(self, team: int, slot: int, x: int, y: int) -> bool:
        """Deploy hand[slot] at tile (x, y) in absolute coordinates."""
        if not self.can_play(team, slot):
            return False
        p = self.players[team]
        card = p.hand[slot]
        spell = IS_SPELL[card]
        if not spell:
            ok = (y >= 17) if team == 0 else (y <= 14)
            if not ok:
                return False
        name, cost, count, hp, dps, rng_, speed, bonly, _ = CARDS[card]
        p.play(slot)
        cx, cy = x + 0.5, y + 0.5
        if spell:
            for u in self.units:
                if u.team != team and (u.x - cx) ** 2 + (u.y - cy) ** 2 <= rng_ ** 2:
                    u.hp -= dps
            for tw in self.towers:
                if tw.team != team and (tw.x - cx) ** 2 + (tw.y - cy) ** 2 <= (rng_ + 1.0) ** 2:
                    tw.hp -= dps * 0.45
            self.units = [u for u in self.units if u.hp > 0]
            return True
        for i in range(count):
            ox = (i - (count - 1) / 2) * 0.6
            oy = ((i % 2) - 0.5) * 0.4
            self.units.append(Unit(team, card, min(max(cx + ox, 0.3), W - 0.3), cy + oy,
                                   hp, hp, dps, rng_, speed, bonly))
        return True

    # ----------------------------------------------------------------- tick
    def _target_tower(self, u: Unit):
        cands = [t for t in self.towers if t.team != u.team and t.alive]
        princess = [t for t in cands if not t.king]
        pool = princess or cands
        return min(pool, key=lambda t: (t.x - u.x) ** 2 + (t.y - u.y) ** 2) if pool else None

    def _tick(self):
        dt = DT
        for u in self.units:
            tgt_unit = None
            if not u.bonly:
                best = 5.5 ** 2
                for v in self.units:
                    if v.team != u.team:
                        d = (v.x - u.x) ** 2 + (v.y - u.y) ** 2
                        if d < best:
                            best, tgt_unit = d, v
            if tgt_unit is not None:
                tx, ty, tgt, radius = tgt_unit.x, tgt_unit.y, tgt_unit, 0.4
            else:
                tw = self._target_tower(u)
                if tw is None:
                    continue
                tx, ty, tgt, radius = tw.x, tw.y, tw, TOWER_RADIUS
            dist = ((tx - u.x) ** 2 + (ty - u.y) ** 2) ** 0.5
            if dist - radius <= u.rng:
                tgt.hp -= u.dps * dt
                continue
            ax, ay = tx, ty
            # cross the river through the nearest bridge
            on_wrong_side = (u.y > RIVER_Y[1] + 0.5) if ty < RIVER_Y[0] else (u.y < RIVER_Y[0] - 0.5) if ty > RIVER_Y[1] else False
            if on_wrong_side and tgt_unit is None or (on_wrong_side and abs(u.x - tx) > 2):
                bx = min(BRIDGES, key=lambda b: abs(b - u.x))
                if abs(u.x - bx) > 0.5:
                    ax, ay = bx, u.y + (-1 if ty < u.y else 1) * 0.3
                else:
                    ax, ay = bx, ty
            dx, dy = ax - u.x, ay - u.y
            n = (dx * dx + dy * dy) ** 0.5 + 1e-6
            step = u.speed * dt
            u.x += dx / n * step
            u.y += dy / n * step
        for tw in self.towers:
            if not tw.alive:
                continue
            best, tgt = TOWER_RANGE ** 2, None
            for v in self.units:
                if v.team != tw.team:
                    d = (v.x - tw.x) ** 2 + (v.y - tw.y) ** 2
                    if d < best:
                        best, tgt = d, v
            if tgt is not None:
                tgt.hp -= TOWER_DPS * dt
        self.units = [u for u in self.units if u.hp > 0]
        for p in self.players:
            p.elixir = min(10.0, p.elixir + self.elixir_rate() * dt)
        self.t += dt

    def _check_end(self):
        king_down = [t for t in self.towers if t.king and not t.alive]
        if king_down or self.t >= MATCH_SECONDS:
            a, e = self.crowns(0), self.crowns(1)
            if a != e:
                self.winner = 0 if a > e else 1
            else:
                da, de = self.tower_hp(0), self.tower_hp(1)
                self.winner = 0 if da > de + 1 else 1 if de > da + 1 else -1
            self.done = True

    # ----------------------------------------------------------------- step
    def step(self, ally_action=None, enemy_action=None):
        """Actions are (slot, x, y) or None. Returns reward for ally."""
        before = self.tower_hp(1) - self.tower_hp(0)
        e_before = self.players[0].elixir
        if enemy_action is not None:
            self.play(1, *enemy_action)
        invalid = False
        if ally_action is not None:
            invalid = not self.play(0, *ally_action)
        for _ in range(TICKS_PER_STEP):
            self._tick()
            self._check_end()
            if self.done:
                break
        after = self.tower_hp(1) - self.tower_hp(0)
        reward = (before - after) / TOTAL_TOWER_HP * 2.0       # damage dealt - taken
        if self.players[0].elixir >= 9.99:
            reward -= 0.002                                     # don't sit on full elixir
        if invalid:
            reward -= 0.01
        if self.done:
            reward += {0: 1.0, 1: -1.0, -1: 0.0}[self.winner]
        return reward

    # ------------------------------------------------------------------ obs
    def observe(self):
        """Returns (grid[N_CH,H,W], vec[...], card_mask[5]) for the ally."""
        g = np.zeros((N_CH, H, W), dtype=np.float32)
        for u in self.units:
            xi, yi = min(int(u.x), W - 1), min(max(int(u.y), 0), H - 1)
            ch = 0 if u.team == 0 else 1
            g[ch, yi, xi] += u.hp / 100.0
            g[5 if u.team == 0 else 6, yi, xi] += u.dps / 20.0
        for tw in self.towers:
            r = 2 if tw.king else 1
            x0, y0 = int(tw.x) - r, int(tw.y) - r
            ch = 2 if tw.team == 0 else 3
            g[ch, max(y0, 0):y0 + 2 * r + 1, max(x0, 0):x0 + 2 * r + 1] = max(tw.hp, 0) / tw.maxhp
        g[4, 17:, :] = 1.0
        p = self.players[0]
        vec = np.zeros(2 + 4 * (N_CARDS + 2) + N_CARDS + 2, dtype=np.float32)
        vec[0] = p.elixir / 10.0
        vec[1] = self.t / MATCH_SECONDS
        k = 2
        mask = np.zeros(5, dtype=bool)
        mask[4] = True  # no-op always allowed
        for s, c in enumerate(p.hand):
            vec[k + c] = 1.0
            vec[k + N_CARDS] = CARD_COST[c] / 10.0
            aff = CARD_COST[c] <= p.elixir + 1e-6
            vec[k + N_CARDS + 1] = float(aff)
            mask[s] = aff
            k += N_CARDS + 2
        vec[k + p.queue[0]] = 1.0
        k += N_CARDS
        vec[k] = (self.crowns(0) - self.crowns(1)) / 3.0
        vec[k + 1] = (self.tower_hp(0) - self.tower_hp(1)) / TOTAL_TOWER_HP * 2
        return g, vec, mask


VEC_DIM = 2 + 4 * (N_CARDS + 2) + N_CARDS + 2


# ------------------------------------------------------------------ opponents
class ScriptedBot:
    """Baseline: plays a random affordable card, reacting to attackers' lane."""

    def __init__(self, sim: ClashSim, team: int = 1, aggression: float = 0.25, seed=None):
        self.sim, self.team, self.p = sim, team, aggression
        self.rng = random.Random(seed)

    def act(self):
        sim, team = self.sim, self.team
        pl = sim.players[team]
        affordable = [s for s in range(4) if sim.can_play(team, s)]
        if not affordable or self.rng.random() > self.p * (1.6 if pl.elixir > 8 else 1.0):
            return None
        slot = self.rng.choice(affordable)
        card = pl.hand[slot]
        threats = [u for u in sim.units if u.team != team and u.y < 17]
        if IS_SPELL[card]:
            if not threats:
                return None
            t = max(threats, key=lambda u: u.hp)
            return slot, int(t.x), int(t.y)
        lane = (3 if threats[0].x < 9 else 14) if threats and self.rng.random() < .7 else self.rng.choice((3, 14))
        return slot, lane + self.rng.choice((-1, 0, 1)), self.rng.randint(3, 10)


def random_agent_action(sim: ClashSim, rng: random.Random):
    """'Random card, random tile' baseline from the problem statement."""
    slot = rng.randrange(5)
    if slot == 4:
        return None
    card = sim.players[0].hand[slot]
    m = valid_tile_mask(card)
    ys, xs = np.nonzero(m)
    i = rng.randrange(len(ys))
    return slot, int(xs[i]), int(ys[i])
