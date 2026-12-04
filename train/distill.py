"""Distill a compact student policy from the scripted teacher in the local battle engine.

Teacher actions come from the engine's built-in scripted bot. Student weights start blank.
"""

from __future__ import annotations
import os

import argparse
import copy
import csv
import time
from pathlib import Path

import numpy as np
import torch
from crforge_env import ScriptedBot, VectorBattle, evaluate, random_opponent
from crforge_env.adapters import V4Adapter, provenance
from crforge_env.evaluation import policy_adapters
from crforge_env.fields import Registry
from torch import nn

from train import Policy, as_player

DECK = "Cannon,Fireball,HogRider,IceGolemite,IceSpirits,Musketeer,Skeletons,Log"
INSTALL = os.environ.get("ARENA_ENGINE_INSTALL", r"X:\Projects\cochack\engine\env\build\install\env")
TABLES = os.environ.get("ARENA_TABLES", r"X:\DevCache\engine\tables\17.456.261209")
TEACHER = "engine ScriptedBot (labels only)"
CURVE_COLUMNS = "update decisions seconds episodes wins losses draws truncated win_rate opponent"


def as_greedy(model: Policy, obs_ints: int, device: torch.device):
    """The model as a ``(observation, mask, rng) -> action`` policy taking its argmax."""

    def play(observation: np.ndarray, mask: np.ndarray, rng: np.random.Generator) -> int:
        with torch.no_grad():
            logits, _ = model(
                torch.from_numpy(observation[None, :obs_ints].copy()).to(device),
                torch.from_numpy(mask[None].astype(bool)).to(device),
            )
        return int(logits[0].argmax().item())

    return play


def distill(args: argparse.Namespace) -> None:
    torch.manual_seed(args.seed)
    rng = np.random.default_rng(args.seed)
    device = torch.device(args.device)
    deck = args.deck.split(",")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    engine = dict(install=args.install, tables=args.tables)

    with VectorBattle(args.envs, args.threads, **engine) as vector:
        s = vector.schema
        vector.write_metadata(out / "metadata.json")
        entities = min(args.entities, s.max_entities)
        obs_ints = s.header_ints + entities * s.entity_ints
        wait = int(s.wait)
        model = Policy(
            s, vector.vocabulary_size, entities, width=args.width, depth=args.depth,
            entity_width=args.entity_width, head_width=args.head_width,
        ).to(device)  # fmt: skip
        params = sum(p.numel() for p in model.parameters())
        print(f"model parameters: {params:,} (random init)", flush=True)
        if params >= 10_000_000:
            raise SystemExit(f"{params:,} parameters breaks the PS-AI-02 limit of 10M")
        optimizer = torch.optim.Adam(model.parameters(), lr=args.lr, eps=1e-5)

        teacher = ScriptedBot()
        teacher.bind(vector)
        scripted_opp = ScriptedBot()
        scripted_opp.bind(vector)

        env_at = np.arange(args.envs)
        seat_at = env_at % 2
        opp_at = 1 - seat_at
        opp_rng = np.random.default_rng([args.seed, 99])
        teacher_rng = np.random.default_rng([args.seed, 7])
        dagger_rng = np.random.default_rng([args.seed, 13])
        opponent_rngs = [np.random.default_rng([args.seed, i]) for i in range(args.envs)]

        def draw():
            return scripted_opp if opp_rng.random() < args.scripted_opp else random_opponent

        opponents = [draw() for _ in range(args.envs)]

        registry = Registry.from_metadata(vector.metadata["fields"])
        v4 = V4Adapter(s)
        v4.bind(registry)
        record = provenance(
            {
                "learner": [v4],
                "teacher": policy_adapters(teacher, registry),
                "opponent": policy_adapters(scripted_opp, registry)
                + policy_adapters(random_opponent, registry),
            },
            registry,
        )

        def checkpoint(step: int, decisions: int, **extra) -> dict:
            return {
                "model": model.state_dict(), "args": vars(args), "metadata": vector.metadata,
                "entities": entities, "update": step, "decisions": decisions,
                "provenance": record, "parameters": params, "teacher": TEACHER, **extra,
            }  # fmt: skip

        # teacher.csv: the teacher's own win rates, the reference line.
        with (out / "teacher.csv").open("w", newline="") as file:
            writer = csv.writer(file)
            writer.writerow("player episodes wins losses draws truncated win_rate opponent".split())
            for name, opp in (("random", random_opponent), ("scripted", ScriptedBot())):
                r = evaluate(ScriptedBot(), opp, deck=deck, episodes=args.eval_episodes,
                             seed=args.seed + 1, **engine)  # fmt: skip
                writer.writerow(["teacher", r.episodes, r.wins, r.losses, r.draws, r.truncated,
                                 f"{r.win_rate:.3f}", name])  # fmt: skip
                print(f"teacher vs {name}: {r.wins} of {r.episodes} ({r.win_rate:.2f})", flush=True)

        with (out / "curve.csv").open("w", newline="") as file:
            csv.writer(file).writerow(CURVE_COLUMNS.split())
        best = {"rate": -1.0}

        eval_time = {"seconds": 0.0}

        def evaluation(step: int, decisions: int, seconds: float) -> None:
            began = time.time()
            # evaluate() asks for one decision at a time: a CPU copy answers ~3x faster than the GPU.
            player_model = copy.deepcopy(model).cpu().eval()
            cpu = torch.device("cpu")
            scores = {}
            for name, make in (("random", lambda: random_opponent), ("scripted", ScriptedBot)):
                for mode, player in (("sampled", as_player), ("greedy", as_greedy)):
                    r = evaluate(player(player_model, obs_ints, cpu), make(), deck=deck,
                                 episodes=args.eval_episodes, seed=args.seed + 1, **engine)  # fmt: skip
                    label = name if mode == "sampled" else f"{name}_greedy"
                    scores[(name, mode)] = r.win_rate
                    with (out / "curve.csv").open("a", newline="") as file:
                        csv.writer(file).writerow(
                            [step, decisions, round(seconds), r.episodes, r.wins, r.losses,
                             r.draws, r.truncated, f"{r.win_rate:.3f}", label]
                        )  # fmt: skip
                    print(f"eval   step {step:6d}  vs {label}: {r.wins} of {r.episodes} "
                          f"({r.win_rate:.2f}), {r.losses} lost, {r.draws} drawn, "
                          f"{r.truncated} cut short", flush=True)  # fmt: skip
            eval_time["seconds"] += time.time() - began
            torch.save(checkpoint(step, decisions), out / "policy.pt")
            torch.save(checkpoint(step, decisions), out / f"checkpoint_{step:06d}.pt")
            mode = max(("sampled", "greedy"), key=lambda m: scores[("scripted", m)])
            if scores[("scripted", mode)] > best["rate"]:
                best["rate"] = scores[("scripted", mode)]
                torch.save(checkpoint(step, decisions, eval_mode=mode), out / "best.pt")

        # The replay buffer, on the device.
        cap = args.buffer
        buf_obs = torch.zeros((cap, obs_ints), dtype=torch.int32, device=device)
        buf_mask = torch.zeros((cap, s.actions), dtype=torch.bool, device=device)
        buf_label = torch.zeros(cap, dtype=torch.long, device=device)
        size = head = 0

        log = (out / "train_log.csv").open("w", newline="")
        log_writer = csv.writer(log)
        log_writer.writerow(
            "step decisions seconds loss accuracy acc_nonwait beta buffer_size".split()
        )

        vector.reset([int(x) for x in rng.integers(0, 2**31, args.envs)], deck, deck)
        resetting = np.zeros(args.envs, dtype=bool)
        start, decisions, step, illegal = time.time(), 0, 0, 0
        evaluation(0, 0, 0.0)
        next_eval = time.time() + args.eval_every_min * 60
        window = {"loss": 0.0, "acc": 0.0, "nw_hit": 0.0, "nw_n": 0.0, "n": 0}

        while time.time() - start < args.minutes * 60:
            elapsed = time.time() - start - eval_time["seconds"]  # training time, evals left out
            beta = args.beta_max * min(1.0, elapsed / max(args.beta_minutes * 60, 1e-9))
            observations = vector.observations[env_at, seat_at, :obs_ints]
            masks = vector.masks[env_at, seat_at].astype(bool)
            with torch.no_grad():
                logits, _ = model(
                    torch.from_numpy(observations).to(device), torch.from_numpy(masks).to(device)
                )
                student = torch.distributions.Categorical(logits=logits).sample().cpu().numpy()
            use_student = dagger_rng.random(args.envs) < beta
            keep_wait = dagger_rng.random(args.envs) < args.wait_keep

            rows, labels = [], []
            for i in np.flatnonzero(~resetting):
                seat = seat_at[i]
                legal = np.flatnonzero(masks[i])
                if len(legal) > 1:
                    label = int(teacher(vector.observations[i, seat], vector.masks[i, seat],
                                        teacher_rng))  # fmt: skip
                    if not masks[i, label]:
                        illegal += 1
                        label = wait if masks[i, wait] else int(legal[0])
                    elif label != wait or keep_wait[i]:
                        rows.append(i)
                        labels.append(label)
                else:
                    label = int(legal[0]) if len(legal) else wait
                vector.actions[i, seat] = int(student[i]) if use_student[i] else label
                vector.actions[i, opp_at[i]] = int(
                    opponents[i](vector.observations[i, opp_at[i]], vector.masks[i, opp_at[i]],
                                 opponent_rngs[i])
                )  # fmt: skip
            decisions += int((~resetting).sum())
            vector.step()
            done = vector.dones.astype(bool)
            for i in np.flatnonzero(done & ~resetting):
                opponents[i] = draw()
            resetting = done

            if rows:
                n = len(rows)
                at = (head + torch.arange(n, device=device)) % cap
                buf_obs[at] = torch.from_numpy(observations[rows]).to(device)
                buf_mask[at] = torch.from_numpy(masks[rows]).to(device)
                buf_label[at] = torch.tensor(labels, dtype=torch.long, device=device)
                head, size = (head + n) % cap, min(cap, size + n)

            if size >= args.min_buffer:
                for _ in range(args.grad_steps):
                    index = torch.randint(0, size, (args.batch,), device=device)
                    target = buf_label[index]
                    out_logits, _ = model(buf_obs[index], buf_mask[index])
                    loss = nn.functional.cross_entropy(out_logits, target)
                    optimizer.zero_grad()
                    loss.backward()
                    nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                    optimizer.step()
                    step += 1
                    with torch.no_grad():
                        hit = (out_logits.argmax(1) == target).float()
                        nonwait = (target != wait).float()
                        window["loss"] += loss.item()
                        window["acc"] += hit.mean().item()
                        window["nw_hit"] += (hit * nonwait).sum().item()
                        window["nw_n"] += nonwait.sum().item()
                        window["n"] += 1
                    if step % 50 == 0:
                        k, seconds = window["n"], time.time() - start
                        acc_nw = window["nw_hit"] / max(window["nw_n"], 1.0)
                        row = [step, decisions, round(seconds), f"{window['loss'] / k:.5f}",
                               f"{window['acc'] / k:.4f}", f"{acc_nw:.4f}", f"{beta:.3f}", size]
                        log_writer.writerow(row)
                        log.flush()
                        print(f"step {step:6d}  decisions {decisions:9d}  "
                              f"{decisions / max(seconds - eval_time['seconds'], 1e-9):6.0f}/s"
                              f"  loss {row[3]}  acc {row[4]}  "
                              f"acc_nonwait {row[5]}  beta {beta:.2f}  buffer {size}"
                              f"{f'  illegal labels {illegal}' if illegal else ''}", flush=True)
                        window = {"loss": 0.0, "acc": 0.0, "nw_hit": 0.0, "nw_n": 0.0, "n": 0}

            if time.time() >= next_eval:
                evaluation(step, decisions, time.time() - start)
                next_eval = time.time() + args.eval_every_min * 60
        evaluation(step, decisions, time.time() - start)
        log.close()


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--install", default=INSTALL, help="the env module's installed distribution")
    p.add_argument("--tables", default=TABLES, help="the game tables folder of a data version")
    p.add_argument("--out", default="runs/distill", help="the run folder")
    p.add_argument("--deck", default=DECK, help="eight card row names, played by both sides")
    p.add_argument("--envs", type=int, default=64, help="battles stepped together")
    p.add_argument("--threads", type=int, default=8, help="JVM threads stepping them")
    p.add_argument("--entities", type=int, default=64, help="entity rows the encoder reads")
    p.add_argument("--width", type=int, default=256, help="trunk width")
    p.add_argument("--depth", type=int, default=1, help="1 = original trunk; +1 per residual block")
    p.add_argument("--entity-width", type=int, default=64, help="per-entity encoder width")
    p.add_argument("--head-width", type=int, default=128, help="slot and tile head width")
    p.add_argument("--minutes", type=float, default=60.0, help="wall-clock budget")
    p.add_argument("--lr", type=float, default=3e-4)
    p.add_argument("--batch", type=int, default=1024)
    p.add_argument("--grad-steps", type=int, default=1, help="gradient steps per env step")
    p.add_argument("--buffer", type=int, default=150_000, help="replay rows kept on the device")
    p.add_argument("--min-buffer", type=int, default=20_000, help="rows before training starts")
    p.add_argument("--wait-keep", type=float, default=0.3, help="share of wait-labelled rows kept")
    p.add_argument("--beta-max", type=float, default=0.5, help="DAgger: max student-action share")
    p.add_argument("--beta-minutes", type=float, default=20.0, help="DAgger: minutes to beta-max")
    p.add_argument("--scripted-opp", type=float, default=0.7, help="P(opponent is ScriptedBot)")
    p.add_argument("--eval-every-min", type=float, default=5.0)
    p.add_argument("--eval-episodes", type=int, default=32)
    p.add_argument("--device", default="cuda", help="cpu or cuda")
    p.add_argument("--seed", type=int, default=0)
    distill(p.parse_args(argv))


if __name__ == "__main__":
    main()
