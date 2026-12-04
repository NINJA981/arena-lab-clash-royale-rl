"""Self-evaluation group, deck-combination sweep, and lockup diagnostics for cr-agent.

Compares cr-agent (checkpoints/bc/final.pt) against the Arena Lab baseline
and saves results to runs/self_eval_arena_lab.json.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
import torch

from agent.common import EVAL_SEED0, EVAL_TEMPS, ROOT, evaluate, load_policy
from agent.model import device
from sim.env import COLS, CREnv, ROWS, TILES

OUT_PATH = ROOT / "runs" / "self_eval_arena_lab.json"

OPPONENT_DECKS: dict[str, list[str] | str] = {
    "Default Mirror": "default",
    "Random Decks": "random",
    "Hog Cycle": ["hog-rider", "musketeer", "knight", "skeletons", "cannon", "fireball", "zap", "arrows"],
    "PEKKA Bridge": ["pekka", "prince", "electro-wizard", "minions", "wizard", "fireball", "zap", "arrows"],
    "Royal Giant": ["royal-giant", "cannon", "skeletons", "minions", "fireball", "zap", "knight", "archers"],
    "Air Balloon": ["balloon", "baby-dragon", "minions", "bats", "tombstone", "fireball", "arrows", "knight"],
}

PLAYER_DECK_VARIANTS: dict[str, list[str] | str] = {
    "Giant Beatdown (Default)": "default",
    "Giant + Zap (for Arrows)": ["knight", "archers", "giant", "fireball", "musketeer", "mini-pekka", "baby-dragon", "zap"],
    "Giant + Valkyrie (for Knight)": ["valkyrie", "archers", "giant", "fireball", "musketeer", "mini-pekka", "baby-dragon", "arrows"],
    "Giant + Hog (for Mini Pekka)": ["knight", "archers", "giant", "fireball", "musketeer", "hog-rider", "baby-dragon", "arrows"],
    "Giant + Wizard (for Archers)": ["knight", "wizard", "giant", "fireball", "musketeer", "mini-pekka", "baby-dragon", "arrows"],
    "Giant + Minions (for Baby Dragon)": ["knight", "archers", "giant", "fireball", "musketeer", "mini-pekka", "minions", "arrows"],
}


@torch.no_grad()
def eval_with_lockup(policy, n_games: int = 50, workers: int = 8, player_deck: list[str] | str = "default", enemy_deck: list[str] | str = "default", opponent=None) -> dict:
    dev = next(policy.parameters()).device
    policy.eval()
    enemy = "policy" if opponent is not None else "bot"
    heat = np.zeros((ROWS, COLS), dtype=np.int64)
    results = [None] * n_games

    # Lockup counters
    total_steps = np.zeros(n_games, dtype=np.int64)
    cap_steps = np.zeros(n_games, dtype=np.int64)
    cap_wait_steps = np.zeros(n_games, dtype=np.int64)
    consec_cap_wait = np.zeros(n_games, dtype=np.int64)
    max_consec_cap_wait = np.zeros(n_games, dtype=np.int64)

    with CREnv(n_games, workers, player_deck=player_deck, enemy_deck=enemy_deck, enemy=enemy) as env:
        obs, mask = env.reset(seeds=[EVAL_SEED0 + i for i in range(n_games)])
        active = np.ones(n_games, dtype=bool)
        while active.any():
            a, _, _ = policy.act(torch.from_numpy(obs).to(dev), torch.from_numpy(mask).to(dev), **EVAL_TEMPS)
            a = a.cpu().numpy()

            # Elixir is at obs[:, 384] (normalized /10.0)
            elixir = obs[:, 384] * 10.0
            has_legal_play = mask[:, 1:].any(axis=1)
            at_cap = active & (elixir >= 9.5) & has_legal_play
            cap_wait = at_cap & (a == 0)

            total_steps[active] += 1
            cap_steps[at_cap] += 1
            cap_wait_steps[cap_wait] += 1
            consec_cap_wait[cap_wait] += 1
            consec_cap_wait[~cap_wait] = 0
            max_consec_cap_wait = np.maximum(max_consec_cap_wait, consec_cap_wait)

            ea = None
            if opponent is not None:
                ea, _, _ = opponent.act(torch.from_numpy(env.enemy_obs).to(dev), torch.from_numpy(env.enemy_mask).to(dev), **EVAL_TEMPS)
                ea = ea.cpu().numpy()
            obs, mask, _, done, infos = env.step(a, ea)
            for i in np.flatnonzero(active & env.played):
                t = (a[i] - 1) % TILES
                heat[t // COLS, t % COLS] += 1
            for i in np.flatnonzero(active & done):
                results[i] = infos[i]
                active[i] = False

    w = sum(r["winner"] == "player" for r in results)
    l = sum(r["winner"] == "enemy" for r in results)
    return {
        "n_games": n_games,
        "win_rate": w / n_games,
        "loss_rate": l / n_games,
        "draw_rate": (n_games - w - l) / n_games,
        "crowns_for": float(np.mean([r["crowns"][0] for r in results])),
        "crowns_against": float(np.mean([r["crowns"][1] for r in results])),
        "cards_per_game": float(np.mean([r["cards_played"] for r in results])),
        "cap_step_share": float(cap_steps.sum() / max(1, total_steps.sum())),
        "cap_wait_lockup_rate": float(cap_wait_steps.sum() / max(1, cap_steps.sum())),
        "mean_max_consec_cap_wait_s": float(max_consec_cap_wait.mean() * 0.5),
        "heatmap": heat.tolist(),
    }


def main():
    t0 = time.time()
    dev = device()
    policy, meta = load_policy(ROOT / "checkpoints" / "bc" / "final.pt", dev)

    self_eval_group = []
    for label, edeck, opp in [
        ("Model 2 vs Bot (Default Mirror)", "default", None),
        ("Model 2 vs Self-Play (Model 2)", "default", policy),
        ("Model 2 vs Bot (Random Decks)", "random", None),
    ]:
        res = eval_with_lockup(policy, n_games=20, workers=4, enemy_deck=edeck, opponent=opp)
        self_eval_group.append({"name": label, **{k: v for k, v in res.items() if k != "heatmap"}})
        if label == "Model 2 vs Bot (Default Mirror)":
            mirror_heatmap = res["heatmap"]

    opponent_sweep = []
    for name, edeck in OPPONENT_DECKS.items():
        res = eval_with_lockup(policy, n_games=20, workers=4, enemy_deck=edeck)
        opponent_sweep.append({"opponent_deck": name, **{k: v for k, v in res.items() if k != "heatmap"}})

    player_sweep = []
    for name, pdeck in PLAYER_DECK_VARIANTS.items():
        res = eval_with_lockup(policy, n_games=20, workers=4, player_deck=pdeck, enemy_deck="default")
        player_sweep.append({"player_deck": name, **{k: v for k, v in res.items() if k != "heatmap"}})

    payload = {
        "ts": time.time(),
        "wall_s": round(time.time() - t0, 2),
        "checkpoint": "checkpoints/bc/final.pt",
        "meta": meta,
        "mirror_heatmap": mirror_heatmap,
        "self_eval_group": self_eval_group,
        "opponent_sweep": opponent_sweep,
        "player_sweep": player_sweep,
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Saved {OUT_PATH} in {payload['wall_s']}s")


if __name__ == "__main__":
    main()
