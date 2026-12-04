"""Shared contracts of PS-AI-02 (owned by agent 4, the bridge). Other agents import from here.

Coordinates: the engine's arena is 18 columns x 32 rows of tiles, 1000 units a tile, in OUR seat's
frame: tile (tx, ty) with tx 0..17 left to right and ty 0..31 from our king tower up to the enemy's.
Unit positions are game units (x = tx*1000 + 500 is a tile centre).

Card names are engine row names exactly ("Knight", "HogRider", "IceGolemite", "Log", ...), as
listed in engine/python/runs/exp1_vs_random/metadata.json, key "vocabulary" -> "names".

Do not change these shapes without asking the lead.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Optional

COLS, ROWS, TILE_UNITS = 18, 32, 1000
WIDTH_UNITS, HEIGHT_UNITS = COLS * TILE_UNITS, ROWS * TILE_UNITS
HAND_SLOTS = 4
SCREENS = ("battle", "menu", "end", "unknown")
TOWER_KEYS = ("own_left", "own_king", "own_right", "enemy_left", "enemy_king", "enemy_right")


@dataclass
class Unit:
    card: str  # engine row name
    side: int  # 0 = ours, 1 = enemy
    x: int  # units in our frame, 0..18000
    y: int  # units in our frame, 0..32000
    conf: float


@dataclass
class GameView:
    t: float  # capture time, time.monotonic()
    screen: str  # "battle" | "menu" | "end" | "unknown"
    elixir: float  # 0..10, ours
    hand: list[Optional[str]]  # 4 slots, left to right
    next_card: Optional[str]
    hand_ready: list[bool]  # slot affordable now
    towers: dict[str, float]  # TOWER_KEYS -> hp fraction 0..1
    clock_s: Optional[float]  # battle time left, seconds
    units: list[Unit] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> "GameView":
        d = dict(d)
        d["units"] = [Unit(**u) for u in d.get("units", [])]
        return GameView(**d)


@dataclass(frozen=True)
class Play:
    """What the model asks for: play hand slot `slot` (0..3, left to right) at tile (tx, ty).
    `None` in place of a Play means wait."""

    slot: int
    tx: int
    ty: int

    def centre_units(self) -> tuple[int, int]:
        return self.tx * TILE_UNITS + TILE_UNITS // 2, self.ty * TILE_UNITS + TILE_UNITS // 2


def empty_view(t: float = 0.0) -> GameView:
    """A view with nothing read (screen 'unknown'), for stubs and tests."""
    return GameView(
        t=t, screen="unknown", elixir=0.0, hand=[None] * HAND_SLOTS, next_card=None,
        hand_ready=[False] * HAND_SLOTS, towers={k: 1.0 for k in TOWER_KEYS}, clock_s=None,
        units=[],
    )  # fmt: skip


# decisions.jsonl: one JSON object per line, appended by the bridge (bridge/decisions.py writes it):
# {"t": 12.34, "elixir": 7.4, "hand": ["Knight","Zap","Giant","Arrows"],
#  "towers": {"own_left":1.0,"own_king":1.0,"own_right":0.82,"enemy_left":0.6,"enemy_king":1.0,
#             "enemy_right":1.0},
#  "top": [{"action":"Musketeer@9,12","p":0.61},{"action":"wait","p":0.12}],
#  "chosen": {"slot":2,"card":"Musketeer","tx":9,"ty":12},      # null for a wait
#  "heat": [[0.0, ...18 cols] ... 32 rows],                      # heat[ty][tx], summed over slots
#  "strategy": {"id":"S7","name":"Hog counter","p":0.82},        # may be null
#  "latency_ms": {"vision": 41.0, "model": 3.1, "tap": 22.0}}
