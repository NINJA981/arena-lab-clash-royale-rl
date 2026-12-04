"""Arena Lab (http://127.0.0.1:8765) client and analytic dataset processor.

Integrates Arena Lab's live /api/meta and /api/export/dataset.zip into cr-agent
for:
  1. Heatmap generation (deploy_blue/red, presence_blue/red, snapshot growth)
  2. Simulated baseline metrics (battles.csv, cards.csv)
  3. Self-evaluation lag comparison (cr-agent vs Arena Lab baseline)
  4. Deck combination & maximum win-rate analysis
  5. Lockup diagnostics (elixir-cap stalls, play-gap delays, tempo loss)
"""
from __future__ import annotations

import io
import json
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT / "tmp" / "arena_lab"
SELF_EVAL_CACHE = ROOT / "runs" / "self_eval_arena_lab.json"
DEFAULT_ARENA_LAB_URL = "http://127.0.0.1:8765"


@dataclass
class ArenaLabDataset:
    source: str
    battles: pd.DataFrame
    plays: pd.DataFrame
    cards: pd.DataFrame
    heatmaps: dict[str, Any]
    snapshots: list[dict[str, Any]]
    metadata: dict[str, Any]
    meta_api: dict[str, Any]


def _fetch_bytes(url: str, timeout: float = 5.0) -> bytes:
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return resp.read()


def load_arena_lab_dataset(
    base_url: str = DEFAULT_ARENA_LAB_URL,
    prefer_live: bool = True,
) -> ArenaLabDataset:
    """Load Arena Lab analytic datasets from live HTTP API or local cache."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    meta_api: dict[str, Any] = {}
    source = "cache"

    if prefer_live:
        try:
            zip_bytes = _fetch_bytes(f"{base_url.rstrip('/')}/api/export/dataset.zip", timeout=8.0)
            (CACHE_DIR / "dataset.zip").write_bytes(zip_bytes)
            with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
                zf.extractall(CACHE_DIR)
            meta_bytes = _fetch_bytes(f"{base_url.rstrip('/')}/api/meta", timeout=5.0)
            meta_api = json.loads(meta_bytes.decode("utf-8"))
            (CACHE_DIR / "meta_api.json").write_text(json.dumps(meta_api), encoding="utf-8")
            source = f"live ({base_url})"
        except (urllib.error.URLError, TimeoutError, OSError, zipfile.BadZipFile):
            pass

    if not meta_api and (CACHE_DIR / "meta_api.json").exists():
        meta_api = json.loads((CACHE_DIR / "meta_api.json").read_text(encoding="utf-8"))

    battles = pd.read_csv(CACHE_DIR / "battles.csv")
    plays = pd.read_csv(CACHE_DIR / "plays.csv")
    cards = pd.read_csv(CACHE_DIR / "cards.csv")
    heatmaps = json.loads((CACHE_DIR / "heatmaps.json").read_text(encoding="utf-8"))
    snapshots = json.loads((CACHE_DIR / "snapshots.json").read_text(encoding="utf-8"))
    metadata = json.loads((CACHE_DIR / "metadata.json").read_text(encoding="utf-8"))

    return ArenaLabDataset(
        source=source,
        battles=battles,
        plays=plays,
        cards=cards,
        heatmaps=heatmaps,
        snapshots=snapshots,
        metadata=metadata,
        meta_api=meta_api,
    )


def compute_baseline_summary(ds: ArenaLabDataset) -> dict[str, Any]:
    """Summarize Arena Lab's simulated runs as the baseline model."""
    b = ds.battles
    n = len(b)
    wins = int((b["outcome"] == "blue").sum())
    losses = int((b["outcome"] == "red").sum())
    draws = int((b["outcome"] == "draw").sum())
    return {
        "n_battles": n,
        "win_rate": wins / max(1, n),
        "loss_rate": losses / max(1, n),
        "draw_rate": draws / max(1, n),
        "crowns_for": float(b["crowns_blue"].mean()),
        "crowns_against": float(b["crowns_red"].mean()),
        "avg_duration_s": float(b["duration_s"].mean()),
        "cards_per_game": float(b["plays_blue"].mean()),
        "elixir_per_game": float(b["elixir_blue"].mean()),
        "blue_deck": str(b["deck_blue"].mode().iloc[0]) if n else "",
    }


def compute_heatmap_lag(
    agent_heatmap: np.ndarray,
    baseline_heatmap: np.ndarray,
) -> dict[str, Any]:
    """Compare cr-agent 32x18 deployment heatmap against Arena Lab baseline."""
    a = np.asarray(agent_heatmap, dtype=np.float64)
    b = np.asarray(baseline_heatmap, dtype=np.float64)
    a_prob = a / max(1.0, a.sum())
    b_prob = b / max(1.0, b.sum())
    diff = a_prob - b_prob

    l1_dist = float(np.abs(diff).sum())
    cos_sim = float(
        np.sum(a_prob * b_prob)
        / max(1e-12, np.linalg.norm(a_prob) * np.linalg.norm(b_prob))
    )

    # Spatial zone shares (row 0 = blue back line, row 15 = bridge, row 16+ = enemy half)
    def zone_shares(p: np.ndarray) -> dict[str, float]:
        return {
            "backline (rows 0-5)": float(p[:6, :].sum()),
            "mid_def (rows 6-11)": float(p[6:12, :].sum()),
            "bridge (rows 12-16)": float(p[12:17, :].sum()),
            "enemy_half (rows 17-31)": float(p[17:, :].sum()),
            "left_lane (cols 0-8)": float(p[:, :9].sum()),
            "right_lane (cols 9-17)": float(p[:, 9:].sum()),
        }

    az = zone_shares(a_prob)
    bz = zone_shares(b_prob)
    zone_lag = {k: az[k] - bz[k] for k in az}

    return {
        "l1_distance": l1_dist,
        "cosine_similarity": cos_sim,
        "agent_prob": a_prob,
        "baseline_prob": b_prob,
        "diff_prob": diff,
        "agent_zones": az,
        "baseline_zones": bz,
        "zone_lag": zone_lag,
    }


def compute_deck_combination_stats(ds: ArenaLabDataset) -> dict[str, Any]:
    """Analyze maximum win % across deck combinations and card pairings."""
    b = ds.battles.copy()
    b["blue_win"] = (b["outcome"] == "blue").astype(float)

    # Per-opponent-card win rate when blue faces that card
    rows = []
    for rec in b.itertuples():
        for card in str(rec.deck_red).split():
            rows.append((card, rec.blue_win, rec.crowns_blue - rec.crowns_red))
    opp_df = pd.DataFrame(rows, columns=["enemy_card", "blue_win", "crown_diff"])
    opp_summary = (
        opp_df.groupby("enemy_card", as_index=False)
        .agg(games=("blue_win", "count"), blue_win_rate=("blue_win", "mean"), avg_crown_diff=("crown_diff", "mean"))
        .sort_values("blue_win_rate", ascending=False)
    )

    # Blue deck win rate by batch (to see variance and best 20-game block)
    batch_stats = (
        b.groupby("batch", as_index=False)
        .agg(games=("blue_win", "count"), win_rate=("blue_win", "mean"), avg_crowns=("crowns_blue", "mean"))
    )

    # Enemy archetype tags (e.g. heavy beatdown vs cycle vs building-heavy)
    def classify_deck(deck_str: str) -> str:
        toks = set(deck_str.split())
        if {"Golem", "LavaHound", "MegaKnight", "Pekka"} & toks:
            return "Heavy / Beatdown"
        if {"Xbow", "Mortar", "ElixirCollector"} & toks:
            return "Siege / Pump"
        if {"HogRider", "RamRider", "BattleRam", "RoyalHogs"} & toks:
            return "Bridge / Rush"
        return "Mixed / Control"

    b["enemy_archetype"] = b["deck_red"].map(classify_deck)
    arch_summary = (
        b.groupby("enemy_archetype", as_index=False)
        .agg(games=("blue_win", "count"), blue_win_rate=("blue_win", "mean"), crowns_for=("crowns_blue", "mean"), crowns_against=("crowns_red", "mean"))
        .sort_values("blue_win_rate", ascending=False)
    )

    return {
        "overall_blue_win_rate": float(b["blue_win"].mean()),
        "max_batch_win_rate": float(batch_stats["win_rate"].max()) if len(batch_stats) else 0.0,
        "min_batch_win_rate": float(batch_stats["win_rate"].min()) if len(batch_stats) else 0.0,
        "opponent_card_matchups": opp_summary,
        "batch_stats": batch_stats,
        "archetype_summary": arch_summary,
    }


def compute_lockup_diagnostics(ds: ArenaLabDataset) -> dict[str, Any]:
    """Measure elixir-cap lockups, play-gap stalls, and their win-rate cost."""
    p = ds.plays.copy()
    b = ds.battles.copy()
    b["blue_win"] = (b["outcome"] == "blue").astype(float)

    blue_p = p[p["side"] == "blue"].sort_values(["batch", "battle", "time_s"]).copy()
    blue_p["dt_prev"] = blue_p.groupby(["batch", "battle"])["time_s"].diff()

    # Lockup indicators:
    # 1) High-elixir float/cap: elixir_before >= 9.5 when playing
    # 2) Play-gap stall: > 8.0s between consecutive plays
    blue_p["at_cap"] = blue_p["elixir_before"] >= 9.5
    blue_p["long_gap"] = blue_p["dt_prev"] > 8.0

    per_battle = (
        blue_p.groupby(["batch", "battle"], as_index=False)
        .agg(
            plays=("card", "count"),
            cap_plays=("at_cap", "sum"),
            long_gaps=("long_gap", "sum"),
            max_gap_s=("dt_prev", "max"),
            mean_elixir=("elixir_before", "mean"),
        )
    )
    merged = b.merge(per_battle, on=["batch", "battle"], how="left")
    merged["cap_rate"] = merged["cap_plays"] / merged["plays"].clip(lower=1)
    merged["has_lockup"] = (merged["long_gaps"] >= 2) | (merged["cap_rate"] >= 0.4)

    lockup_yes = merged[merged["has_lockup"]]
    lockup_no = merged[~merged["has_lockup"]]

    return {
        "total_blue_plays": int(len(blue_p)),
        "at_cap_share": float(blue_p["at_cap"].mean()),
        "long_gap_share": float(blue_p["long_gap"].fillna(False).mean()),
        "median_gap_s": float(blue_p["dt_prev"].dropna().median()),
        "p95_gap_s": float(blue_p["dt_prev"].dropna().quantile(0.95)),
        "lockup_battle_share": float(merged["has_lockup"].mean()),
        "win_rate_with_lockup": float(lockup_yes["blue_win"].mean()) if len(lockup_yes) else 0.0,
        "win_rate_without_lockup": float(lockup_no["blue_win"].mean()) if len(lockup_no) else 0.0,
        "per_battle": merged,
    }


def load_self_eval_cache() -> dict[str, Any] | None:
    if SELF_EVAL_CACHE.exists():
        return json.loads(SELF_EVAL_CACHE.read_text(encoding="utf-8"))
    return None
