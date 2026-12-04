"""Paths, the engine v4 schema read from a metadata.json with no JVM, and the bridge's facts file."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent  # repo root
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

INSTALL = os.environ.get("ARENA_ENGINE_INSTALL", "")
TABLES = os.environ.get("ARENA_TABLES", "")
DEFAULT_METADATA = Path(os.environ.get("ARENA_METADATA", str(ROOT / "models" / "ppo" / "metadata.json")))
FACTS = Path(__file__).resolve().parent / "facts.json"
HOG26 = "Cannon,Fireball,HogRider,IceGolemite,IceSpirits,Musketeer,Skeletons,Log"
DEFAULT_DECK = "Knight,Archer,Musketeer,Giant,MiniPekka,Fireball,Arrows,Zap"


def set_env() -> None:
    """Optional overrides: set ARENA_JAVA_HOME / ARENA_TMP to relocate the JVM and temp files."""
    if os.environ.get("ARENA_JAVA_HOME"):
        os.environ["JAVA_HOME"] = os.environ["ARENA_JAVA_HOME"]
    if os.environ.get("ARENA_TMP"):
        os.environ["TEMP"] = os.environ["TMP"] = os.environ["ARENA_TMP"]


def static_codes():
    """engine schema Codes without the JVM (schema v4;
    the round-trip test asserts they equal Codes.from_java())."""
    from crforge_env.schema import Codes

    return Codes(
        results={"running": 0, "won": 1, "lost": 2, "draw": 3},
        kinds={"character": 1, "tower": 2, "projectile": 3, "area": 4},
        winner_none=-1, winner_draw=2, deck_size=8, width_units=18000, height_units=32000,
        wait=0, slot_evolution=1, slot_hero=2, form_evolved=1, form_hero=2, no_state=-1,
        no_target=-1, unknown=-1,
    )  # fmt: skip


def load_schema(metadata: dict | str | Path = DEFAULT_METADATA):
    """(Schema, vocabulary names) from a run's metadata.json or a checkpoint's metadata dict."""
    from crforge_env.schema import Schema

    if not isinstance(metadata, dict):
        metadata = json.loads(Path(metadata).read_text(encoding="utf-8"))
    return Schema(metadata, static_codes()), list(metadata["vocabulary"]["names"])


def load_facts(path: Path = FACTS) -> dict:
    if not path.exists():
        raise FileNotFoundError(
            f"{path} is missing: build it once with  python bridge/facts.py  (runs engine sims)"
        )
    return json.loads(path.read_text(encoding="utf-8"))
