"""Round-trip test: engine battle -> view_from_sim -> obs_from_view, compared with the engine's own
seat observation and mask, field by field; and the model's action probabilities on both.

    python bridge/roundtrip.py [--battles 4] [--steps 600] [--effects] [--checkpoint <pt>]

Both seats of every battle are played by the engine's ScriptedBot (or by the checkpoint with
--model-plays), and each seat has its own ObsBuilder fed only GameViews plus the plays it made, as
in the live loop. Writes bridge/roundtrip_report.json and prints a table.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import numpy as np  # noqa: E402
from common import HOG26, INSTALL, TABLES, load_facts, set_env, static_codes  # noqa: E402

from actions import decode  # noqa: E402
from contracts import Play  # noqa: E402
from obs import ObsBuilder  # noqa: E402
from sim_view import view_from_sim  # noqa: E402

# The header fields train.py's Policy reads (SCALED, the towers, the card ids, entity_count).
MODEL_HEADER = {
    "elixir", "elixir_reserved", "enemy_elixir", "crowns", "crowns_enemy", "hand_cost",
    "hand_pending", "hand_refill_ms", "time_ms", "section_left_ms", "full_bar_ms", "overtime",
    "play_open_in_ticks", "pending_count", "hand_card", "next_card", "deck", "enemy_seen",
    "entity_count",
} | {f"{o}_{t}_{k}" for o in ("own", "enemy") for t in ("king", "left", "right")
     for k in ("hp", "max_hp")}  # fmt: skip
MODEL_ENTITY = {"row", "kind", "side", "x", "y", "hp", "max_hp", "dx", "dy", "state", "flags"}


def main(argv=None) -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--battles", type=int, default=4)
    p.add_argument("--steps", type=int, default=600)
    p.add_argument("--deck", default=HOG26)
    p.add_argument("--effects", action="store_true", help="list spells as units too")
    p.add_argument("--checkpoint", default=str(Path(__file__).resolve().parents[1] / "models" / "ppo" / "best.pt"))
    p.add_argument("--no-model", action="store_true", help="skip the policy comparison")
    p.add_argument("--model-plays", action="store_true", help="the checkpoint plays seat 0")
    p.add_argument("--out", default=str(Path(__file__).resolve().parent / "roundtrip_report.json"))
    args = p.parse_args(argv)
    set_env()
    from crforge_env import ScriptedBot, VectorBattle
    from crforge_env.schema import Codes

    facts = load_facts()
    costs = {c: d["cost"] for c, d in facts["cards"].items()}
    deck = args.deck.split(",")
    policy = None
    if args.checkpoint and not args.no_model:
        from policy import ModelPolicy

        policy = ModelPolicy(args.checkpoint)
        deck = policy.deck
    with VectorBattle(args.battles, 2, install=INSTALL, tables=TABLES) as v:
        s, vocab = v.schema, v.vocabulary
        assert Codes.from_java() == static_codes(), "static Codes differ from the JVM's"
        if policy is not None:
            assert policy.vocab == vocab, "the checkpoint's vocabulary differs from the tables'"
        H, E = s.header, s.entity
        bots = [ScriptedBot().bind(v), ScriptedBot().bind(v)]
        rng = np.random.default_rng(7)
        v.reset([500 + i for i in range(args.battles)], deck, deck)
        builders = {(i, seat): ObsBuilder(s, vocab, deck=deck, facts=facts)
                    for i in range(args.battles) for seat in (0, 1)}  # fmt: skip
        hdr_eq, hdr_n, hdr_err = defaultdict(int), defaultdict(int), defaultdict(float)
        ent_eq, ent_n = defaultdict(int), defaultdict(int)
        rows_true = rows_built = rows_matched = 0
        slot_agree = slot_n = 0
        tile_inter = tile_union = 0
        tv, top_agree, pol_n = [], 0, 0
        examples = defaultdict(list)
        state_conf, false_open, false_closed = defaultdict(int), defaultdict(int), defaultdict(int)
        for step in range(args.steps):
            obs, masks = v.observations, v.masks
            actions = np.zeros((args.battles, 2), dtype=np.int32)
            for (i, seat), b in builders.items():
                o, m = obs[i, seat].copy(), masks[i, seat].astype(bool)
                if int(v.infos[i, s.info["reset"]]):
                    b.reset()
                view = view_from_sim(v, i, seat, costs, effects=args.effects)
                built, bmask = b.build(view)
                # header
                for name, idx in H.items():
                    idx = list(idx)
                    eq = np.array_equal(o[idx], built[idx])
                    hdr_eq[name] += eq
                    hdr_n[name] += 1
                    hdr_err[name] += float(np.abs(o[idx].astype(np.int64) - built[idx]).mean())
                    if not eq and len(examples[name]) < 3:
                        examples[name].append([int(step), o[idx].tolist(), built[idx].tolist()])
                # entities: match rows by (side, row, x, y)
                t_rows = s.entities(o)
                b_rows = s.entities(built)
                if not args.effects:
                    t_rows = t_rows[np.isin(t_rows[:, E["kind"]], [1, 2]) & (t_rows[:, E["row"]] >= 0)]
                rows_true += len(t_rows)
                rows_built += len(b_rows)
                pool = {}
                for r in b_rows:
                    pool.setdefault((r[E["side"]], r[E["row"]], r[E["x"]], r[E["y"]]), []).append(r)
                for r in t_rows:
                    key = (r[E["side"]], r[E["row"]], r[E["x"]], r[E["y"]])
                    if pool.get(key):
                        br = pool[key].pop()
                        rows_matched += 1
                        state_conf[f"{int(r[E['kind']])}:{int(r[E['state']])}->{int(br[E['state']])}"] += 1
                        for f, j in E.items():
                            ent_eq[f] += int(r[j] == br[j])
                            ent_n[f] += 1
                            if r[j] != br[j] and len(examples["entity." + f]) < 3:
                                examples["entity." + f].append(
                                    [int(step), vocab[r[E["row"]]], int(r[j]), int(br[j])])
                # mask
                tiles = s.cols * s.rows
                tm = m[1 : s.first_ability].reshape(s.hand_slots, tiles)
                bm = bmask[1 : s.first_ability].reshape(s.hand_slots, tiles)
                for k in range(s.hand_slots):
                    slot_agree += int(tm[k].any() == bm[k].any())
                    slot_n += 1
                    if tm[k].any() and bm[k].any():
                        tile_inter += int((tm[k] & bm[k]).sum())
                        tile_union += int((tm[k] | bm[k]).sum())
                        false_open[view.hand[k]] += int((bm[k] & ~tm[k]).sum())
                        false_closed[view.hand[k]] += int((tm[k] & ~bm[k]).sum())
                    elif tm[k].any() != bm[k].any() and len(examples["mask.slot"]) < 5:
                        examples["mask.slot"].append([int(step), k, view.hand[k], view.elixir,
                                                      bool(tm[k].any()), bool(bm[k].any())])  # fmt: skip
                # the model on both
                if policy is not None and seat == 0:
                    pt, pb = policy.probs(o, m), policy.probs(built, bmask)
                    tv.append(0.5 * float(np.abs(pt - pb).sum()))
                    top_agree += int(np.argmax(pt) == np.argmax(pb))
                    pol_n += 1
                # the seat's action, from the true observation (so both runs see one battle)
                if policy is not None and args.model_plays and seat == 0:
                    a = policy.act(policy.probs(o, m), rng)
                else:
                    a = bots[seat](o, m, rng)
                actions[i, seat] = a
                d = decode(a, s.hand_slots)
                if isinstance(d, Play):
                    b.note_play(d, view.hand[d.slot] or vocab[o[H["hand_card"][d.slot]]], view.t)
            v.step(actions)

        model_hdr = {n: round(hdr_eq[n] / hdr_n[n], 4) for n in H if n in MODEL_HEADER}
        other_hdr = {n: round(hdr_eq[n] / hdr_n[n], 4) for n in H if n not in MODEL_HEADER}
        report = {
            "battles": args.battles, "steps": args.steps, "seats": 2, "effects": args.effects,
            "deck": deck, "checkpoint": args.checkpoint,
            "header_exact_model_read": model_hdr,
            "header_mean_abs_err_model_read": {n: round(hdr_err[n] / hdr_n[n], 2) for n in model_hdr},
            "header_exact_other": other_hdr,
            "entity_rows": {"true": rows_true, "built": rows_built, "matched": rows_matched,
                            "recall": round(rows_matched / max(rows_true, 1), 4),
                            "precision": round(rows_matched / max(rows_built, 1), 4)},
            "entity_fields_exact_on_matched": {f: round(ent_eq[f] / max(ent_n[f], 1), 4) for f in E},
            "mask": {"slot_open_agree": round(slot_agree / max(slot_n, 1), 4),
                     "tile_iou_open_slots": round(tile_inter / max(tile_union, 1), 4),
                     "false_open_tiles_by_card": dict(false_open),
                     "false_closed_tiles_by_card": dict(false_closed)},
            "state_confusion_kind:true->built": dict(sorted(state_conf.items(), key=lambda kv: -kv[1])[:15]),
            "policy": None if not pol_n else {
                "decisions": pol_n, "mean_total_variation": round(float(np.mean(tv)), 4),
                "median_total_variation": round(float(np.median(tv)), 4),
                "argmax_agree": round(top_agree / pol_n, 4)},
            "examples": examples,
        }  # fmt: skip
        Path(args.out).write_text(json.dumps(report, indent=1), encoding="utf-8")
        print(json.dumps({k: v_ for k, v_ in report.items() if k != "examples"}, indent=1))
        print("first mismatches:")
        for k, ex in examples.items():
            print(" ", k, ex[:2])


if __name__ == "__main__":
    main()
