"""Latency benchmark writes the numbers quoted in the README."""

from __future__ import annotations

import json

from agent import bench_latency


def test_latency_benchmark_writes_report(tmp_path, monkeypatch):
    monkeypatch.setattr(bench_latency, "RUNS", tmp_path)
    bench_latency.main(n=20)
    out = json.loads((tmp_path / "latency.json").read_text())
    assert out["decisions"] == 20 and out["threads"] == 1
    assert 0 < out["ms_p50"] <= out["ms_p95"] < 100
