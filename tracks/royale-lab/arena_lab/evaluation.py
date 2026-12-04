"""Held-out comparison using matched battle seeds and Wilson uncertainty intervals."""
import math
import threading
import time

import numpy as np
import torch

from .environment import Arena
from .policy import ArenaPolicy
from .storage import atomic_json


def wilson(wins, games):
    p, z = wins / games, 1.96
    den = 1 + z*z/games
    mid = (p + z*z/(2*games)) / den
    half = z * math.sqrt(p*(1-p)/games + z*z/(4*games*games)) / den
    return [max(0, mid-half), min(1, mid+half)]


class Evaluator:
    def __init__(self):
        self.thread = None
        self.state = {'status': 'idle'}
        self.lock = threading.Lock()

    def start(self, checkpoint, games, seed):
        with self.lock:
            if self.thread and self.thread.is_alive():
                raise ValueError('An evaluation is already running.')
            self.state = {'status': 'running', 'completed': 0, 'total': games * 2, 'results': []}
            self.thread = threading.Thread(target=self._run, args=(checkpoint, games, seed), daemon=True)
            self.thread.start()

    def _run(self, checkpoint, games, seed):
        try:
            ck = torch.load(checkpoint, weights_only=False, map_location='cpu')
            net = ArenaPolicy(ck['obs_dim']); net.load_state_dict(ck['model']); net.eval()
            rows = []
            for kind in ('random', 'trained'):
                wins = losses = draws = 0
                latencies = []
                for n in range(games):
                    arena = Arena(seed + n, ck['config']['reward'], ck['config']['opponent'], ck['config'].get('profile', 'classic'))
                    rng = np.random.default_rng(seed + n)
                    # Isolated generator avoids changing the active trainer's torch RNG.
                    while True:
                        x, m = arena.observation()
                        if kind == 'random':
                            action = int(rng.choice(np.flatnonzero(m)))
                        else:
                            t0 = time.perf_counter()
                            with torch.no_grad():
                                dist, _ = net(torch.from_numpy(x[None]), torch.from_numpy(m[None]))
                                probabilities = dist.probs[0].numpy().astype(np.float64)
                            probabilities /= probabilities.sum()
                            action = int(rng.choice(len(probabilities), p=probabilities))
                            latencies.append((time.perf_counter() - t0) * 1000)
                        _, done, result = arena.step(action)
                        if done:
                            winner = result['winner']
                            wins += winner == 0; losses += winner == 1; draws += winner == 2
                            break
                    self.state = {**self.state, 'completed': self.state['completed'] + 1}
                rows.append({'policy': kind, 'games': games, 'wins': wins, 'losses': losses, 'draws': draws,
                             'win_rate': wins/games, 'wilson95': wilson(wins, games),
                             'inference_ms_mean': float(np.mean(latencies)) if latencies else None,
                             'inference_ms_p95': float(np.percentile(latencies, 95)) if latencies else None})
                self.state = {**self.state, 'results': rows.copy()}
            self.state = {**self.state, 'status': 'completed', 'seed': seed, 'checkpoint': checkpoint.name,
                          'opponent': ck['config']['opponent'], 'action_selection': 'sampled; identical to training',
                          'scope': 'Fixed starter deck, blue seat, alternating lane-push direction; simulator only.'}
            atomic_json(checkpoint.parent / f'evaluation_{ck["generation"]:06d}_{seed}_{games}.json', self.state)
        except Exception as exc:
            self.state = {**self.state, 'status': 'error', 'error': str(exc)}
