"""Atomic run metadata and checkpoint helpers."""
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / 'runs' / 'royale'
RUNS.mkdir(parents=True, exist_ok=True)


def atomic_json(path, data):
    path = Path(path)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(data, indent=2, allow_nan=False))
    os.replace(tmp, path)


def resolve_run(name):
    if not name or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_' for c in name):
        raise ValueError('Use letters, numbers, hyphens and underscores for a run name.')
    return RUNS / name


def list_runs():
    result = []
    for p in sorted(RUNS.iterdir(), reverse=True):
        if not p.is_dir():
            continue
        meta = json.loads((p / 'config.json').read_text()) if (p / 'config.json').exists() else {}
        saves = []
        for f in sorted(p.glob('generation_*.json')):
            saves.append(json.loads(f.read_text()))
        result.append({'name': p.name, 'config': meta, 'checkpoints': saves})
    return result
