"""The live loop: grab -> read_state + detect -> obs_from_view -> model -> Tapper.play, at ~5 Hz,
appending every decision to decisions.jsonl.

    python bridge/run_live.py --checkpoint runs/exp3_small_hog_mix/best.pt            # dry run
    python bridge/run_live.py --checkpoint ... --live --serial bcf75895                 # taps

It imports agents 1-3's modules when they exist and stubs them otherwise:
  vision/state     grab() and read_state(frame) -> GameView   (agent 1)
  vision/detector  detect(frame) -> list[Unit]                (agent 2)
  control          Tapper(serial).play(Play) -> latency_ms    (agent 3)
It sends input ONLY with --live AND a real control.Tapper; otherwise it logs what it would play.
It never plays unless the view's screen is "battle". Training Camp only (team rule).
"""

from __future__ import annotations

import argparse
import importlib
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import numpy as np  # noqa: E402
from common import ROOT, load_facts, set_env  # noqa: E402

from actions import decode  # noqa: E402
from contracts import TOWER_KEYS, GameView, Play, Unit  # noqa: E402
from decisions import DecisionLog  # noqa: E402
from obs import ObsBuilder  # noqa: E402

MIN_PLAY_GAP_S = 0.5


def find(candidates: list[tuple[str, str]]):
    """The first attribute that imports from (module, name) candidates, else None."""
    for module, name in candidates:
        try:
            obj = getattr(importlib.import_module(module), name)
            return obj, f"{module}.{name}"
        except Exception:  # noqa: BLE001 - a missing or broken module means: stub it
            continue
    return None, None


# -- stubs (until agents 1-3 deliver) ---------------------------------------------------------


class StubVision:
    """A fixed battle view (full towers, the deck's first four cards, elixir rising 1 per 2.8 s),
    so the loop can be exercised with no phone. Never used with --live."""

    def __init__(self, deck: list[str]):
        self.deck, self.t0 = deck, time.monotonic()

    def grab(self):
        return None

    def read_state(self, frame) -> GameView:
        t = time.monotonic()
        elixir = min(10.0, 5.0 + (t - self.t0) / 2.8)
        hand = self.deck[:4]
        return GameView(t=t, screen="battle", elixir=elixir, hand=hand, next_card=self.deck[4],
                        hand_ready=[True] * 4, towers={k: 1.0 for k in TOWER_KEYS},
                        clock_s=max(0.0, 180.0 - (t - self.t0)), units=[])  # fmt: skip

    def detect(self, frame) -> list[Unit]:
        return []


def main(argv=None) -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--checkpoint", required=True)
    p.add_argument("--deck", default=None, help="must equal the checkpoint's deck (default: it)")
    p.add_argument("--serial", default="bcf75895")
    p.add_argument("--live", action="store_true", help="send taps through control.Tapper")
    p.add_argument("--hz", type=float, default=5.0)
    p.add_argument("--seconds", type=float, default=0, help="stop after this long (0 = never)")
    p.add_argument("--greedy", action="store_true")
    p.add_argument("--out", default=str(Path(__file__).resolve().parent / "decisions_live.jsonl"))
    p.add_argument("--device", default="cpu")
    args = p.parse_args(argv)
    set_env()
    sys.path.insert(0, str(ROOT))
    from policy import ModelPolicy

    policy = ModelPolicy(args.checkpoint, args.device)
    deck = args.deck.split(",") if args.deck else policy.deck
    if deck != policy.deck:
        raise SystemExit(f"--deck {deck} is not the checkpoint's deck {policy.deck}")

    stub = StubVision(deck)
    grab, grab_src = find([("vision.state.capture", "grab"), ("vision.state", "grab")])
    read_state, rs_src = find([("vision.state", "read_state"), ("vision.state.reader", "read_state"),
                               ("vision.state.read_state", "read_state")])  # fmt: skip
    detect, det_src = find([("vision.detector", "detect"), ("vision.detector.detect", "detect"),
                            ("vision.detector.detector", "detect")])  # fmt: skip
    Tapper, tap_src = find([("control", "Tapper"), ("control.tapper", "Tapper"),
                            ("control.tap", "Tapper")])  # fmt: skip
    using_stub_vision = read_state is None
    grab = grab or stub.grab
    read_state = read_state or stub.read_state
    detect = detect or stub.detect
    print(f"grab: {grab_src or 'STUB'}, read_state: {rs_src or 'STUB'}, detect: {det_src or 'STUB'}, "
          f"tapper: {tap_src or 'none'}", flush=True)  # fmt: skip

    tapper = None
    if args.live:
        if Tapper is None:
            raise SystemExit("--live needs control.Tapper (agent 3); none found, not tapping")
        if using_stub_vision:
            raise SystemExit("--live needs the real vision (agent 1); refusing to tap on a stub")
        try:
            tapper = Tapper(args.serial, screen_ok=lambda: last_screen[0] == "battle")
        except TypeError:
            tapper = Tapper(args.serial)
        print("LIVE: taps go to the phone", args.serial, flush=True)
    else:
        print("dry run: no input is sent to the phone", flush=True)

    facts = load_facts()
    builder = ObsBuilder(policy.schema, policy.vocab, deck=deck, facts=facts)
    log = DecisionLog(args.out)
    rng = np.random.default_rng(0)
    last_screen = ["unknown"]
    last_play_t = -1e9
    period = 1.0 / args.hz
    start = time.monotonic()
    try:
        while not args.seconds or time.monotonic() - start < args.seconds:
            t0, p0 = time.monotonic(), time.perf_counter()
            frame = grab()
            view = read_state(frame)
            if view.screen == "battle":
                view.units = list(detect(frame))
            p1 = time.perf_counter()
            if view.screen != last_screen[0] and view.screen == "battle" and last_screen[0] != "battle":
                builder.reset()  # a new battle
            last_screen[0] = view.screen
            if view.screen != "battle":
                time.sleep(max(0.0, period - (time.monotonic() - t0)))
                continue
            obs, mask = builder.build(view)
            probs = policy.probs(obs, mask)
            action = policy.act(probs, rng, greedy=args.greedy)
            p2 = time.perf_counter()
            d = decode(action, policy.schema.hand_slots)
            tap_ms = 0.0
            if isinstance(d, Play) and view.t - last_play_t >= MIN_PLAY_GAP_S:
                card = view.hand[d.slot]
                if tapper is not None:
                    tap_ms = float(tapper.play(d) or 0.0)
                builder.note_play(d, card, view.t)  # dry run too: the model sees its own plays
                last_play_t = view.t
            elif isinstance(d, Play):
                action = 0  # rate limited: logged as a wait
            log.record(view.t - start, view, probs, action,
                       {"vision": (p1 - p0) * 1000, "model": (p2 - p1) * 1000, "tap": tap_ms},
                       None, extra={"source": "live" if tapper else "dry",
                                    "model": policy.name, "params": policy.parameters})  # fmt: skip
            time.sleep(max(0.0, period - (time.monotonic() - t0)))
    except KeyboardInterrupt:
        pass
    finally:
        log.close()


if __name__ == "__main__":
    main()
