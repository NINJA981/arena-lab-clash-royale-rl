"""Time one live decision (batch of 1) of the shipped policy on CPU. Writes runs/latency.json.

.venv/bin/python -m agent.bench_latency
"""

from __future__ import annotations

import json
import platform
import time

import numpy as np
import torch

from agent.common import EVAL_TEMPS, RUNS, load_policy
from agent.model import ENT_FEATS, GLOBAL_FEATS, MAX_ENTITIES, N_ACTIONS


def main(ckpt: str = "checkpoints/ppo/final.pt", n: int = 1000) -> None:
    torch.set_num_threads(1)
    policy, _ = load_policy(ckpt, dev=torch.device("cpu"))
    obs = torch.zeros(1, MAX_ENTITIES * ENT_FEATS + GLOBAL_FEATS)
    mask = torch.ones(1, N_ACTIONS, dtype=torch.bool)
    with torch.no_grad():
        for _ in range(50):
            policy.act(obs, mask, **EVAL_TEMPS)
        ts = []
        for _ in range(n):
            t0 = time.perf_counter()
            policy.act(obs, mask, **EVAL_TEMPS)
            ts.append((time.perf_counter() - t0) * 1000)
    out = {
        "checkpoint": ckpt,
        "device": "cpu",
        "threads": 1,
        "decisions": n,
        "ms_mean": round(float(np.mean(ts)), 3),
        "ms_p50": round(float(np.median(ts)), 3),
        "ms_p95": round(float(np.percentile(ts, 95)), 3),
        "machine": platform.machine(),
        "torch": torch.__version__,
    }
    RUNS.mkdir(exist_ok=True)
    (RUNS / "latency.json").write_text(json.dumps(out, indent=1))
    print(out)


if __name__ == "__main__":
    main()
