"""Batched PPO, live telemetry and full generation checkpoints."""
import copy
import csv
import hashlib
import importlib.metadata
import json
import os
import random
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import numpy as np
import torch

from .environment import Arena
from .policy import ArenaPolicy
from .storage import atomic_json, resolve_run


class Trainer:
    def __init__(self):
        self.lock = threading.RLock()
        self.thread = None
        self.paused = False
        self.stopping = False
        self.save_requested = False
        self.pace = 0.0
        self.state = {'status': 'idle', 'generation': 0, 'total': 0, 'steps': 0,
                      'episodes': 0, 'arenas': [], 'history': [], 'win_rate': None, 'sps': 0}

    def snapshot(self):
        with self.lock:
            return copy.deepcopy(self.state)

    def update(self, **kwargs):
        with self.lock:
            self.state.update(kwargs)

    def start(self, config, resume=None):
        with self.lock:
            if self.thread and self.thread.is_alive():
                raise ValueError('Stop the active training run before starting another.')
            path = resolve_run(config['name'])
            path.mkdir(exist_ok=False)
            atomic_json(path / 'config.json', config)
            self.paused = self.stopping = self.save_requested = False
            self.pace = float(config.get('pace', 0))
            self.state = {'status': 'starting', 'run': config['name'], 'generation': 0,
                          'total': config['total'], 'steps': 0, 'episodes': 0, 'arenas': [],
                          'history': [], 'win_rate': None, 'sps': 0, 'parameters': None}
            self.thread = threading.Thread(target=self._run, args=(config, resume), daemon=True)
            self.thread.start()

    def control(self, action, value=None):
        with self.lock:
            if action == 'pace':
                self.pace = float(value)
            elif not self.thread or not self.thread.is_alive():
                raise ValueError('There is no active run.')
            elif action == 'pause':
                self.paused = not self.paused
            elif action == 'save':
                self.save_requested = True
                self.state['message'] = 'Save requested; writes after the current PPO update.'
            elif action == 'stop':
                self.stopping = True
                self.paused = False
                self.state['message'] = 'Stopping after this generation; a full checkpoint will be saved.'
            else:
                raise ValueError('Unknown control.')

    def _run(self, cfg, resume):
        path = resolve_run(cfg['name'])
        try:
            torch.set_num_threads(2)
            torch.manual_seed(cfg['seed']); np.random.seed(cfg['seed']); random.seed(cfg['seed'])
            arenas = [Arena(cfg['seed'] + i, cfg['reward'], cfg['opponent'], cfg.get('profile', 'classic')) for i in range(cfg['envs'])]
            obs_dim = len(arenas[0].observation()[0])
            net = ArenaPolicy(obs_dim)
            if net.parameter_count >= 10_000_000:
                raise ValueError('Model exceeds the competition parameter limit.')
            opt = torch.optim.Adam(net.parameters(), lr=3e-4, eps=1e-5)
            generation = total = 0
            recent = []
            history = []
            if resume:
                ck = torch.load(resume, map_location='cpu', weights_only=False)  # our local saves only
                for key in ('envs', 'rollout', 'reward', 'opponent', 'seed', 'profile'):
                    if cfg.get(key, 'classic' if key == 'profile' else None) != ck['config'].get(key, 'classic' if key == 'profile' else None):
                        raise ValueError(f'Resume must preserve {key}; use the source run settings.')
                if ck['engine_version'] != importlib.metadata.version('royalesim'):
                    raise ValueError('Resume requires the original RoyaleSim version.')
                net.load_state_dict(ck['model']); opt.load_state_dict(ck['optimizer'])
                generation, total, recent, history = ck['generation'], ck['steps'], ck['recent'], ck['history']
                for arena, saved in zip(arenas, ck['arenas']):
                    arena.restore(saved)
                torch.set_rng_state(ck['torch_rng']); np.random.set_state(ck['numpy_rng']); random.setstate(ck['python_rng'])
            self.update(parameters=net.parameter_count, generation=generation, steps=total, history=history,
                        status='training', engine_version=importlib.metadata.version('royalesim'))
            atomic_json(path / 'environment.json', arenas[0].env.config())
            atomic_json(path / 'provenance.json', {'initialized_from': str(resume.relative_to(path.parents[2])) if resume else 'random_weights',
                        'seed': cfg['seed'], 'parameters': net.parameter_count, 'torch': torch.__version__,
                        'royalesim': importlib.metadata.version('royalesim'), 'royalegym': importlib.metadata.version('royalegym'),
                        'created_utc': datetime.now(timezone.utc).isoformat(),
                        'code_sha256': {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in __import__('pathlib').Path(__file__).parent.glob('*.py')}})

            def save():
                target = path / f'generation_{generation:06d}.pt'
                data = {'model': net.state_dict(), 'optimizer': opt.state_dict(), 'generation': generation,
                        'steps': total, 'config': cfg, 'obs_dim': obs_dim, 'recent': recent[-100:],
                        'history': history, 'arenas': [a.save() for a in arenas],
                        'torch_rng': torch.get_rng_state(), 'numpy_rng': np.random.get_state(),
                        'python_rng': random.getstate(), 'engine_version': importlib.metadata.version('royalesim')}
                torch.save(data, str(target) + '.tmp'); os.replace(str(target) + '.tmp', target)
                atomic_json(target.with_suffix('.json'), {'generation': generation, 'steps': total,
                            'file': target.name, 'bytes': target.stat().st_size,
                            'sha256': hashlib.sha256(target.read_bytes()).hexdigest(),
                            'saved_utc': datetime.now(timezone.utc).isoformat(),
                            'win_rate': history[-1]['win_rate'] if history else None})
                self.save_requested = False
                self.update(last_saved=generation, message=f'Generation {generation} saved.')

            save()
            last_publish = 0.0
            B, T = cfg['envs'], cfg['rollout']
            with ThreadPoolExecutor(max_workers=min(B, 4)) as pool:
                while generation < cfg['total'] and not self.stopping:
                    start = time.perf_counter()
                    buffer = []
                    for t in range(T):
                        while self.paused and not self.stopping:
                            self.update(status='paused')
                            time.sleep(0.1)
                        self.update(status='training' if not self.stopping else 'stopping')
                        tick_start = time.perf_counter()
                        obs, masks = zip(*(a.observation() for a in arenas))
                        x = torch.from_numpy(np.stack(obs)); mask = torch.from_numpy(np.stack(masks))
                        with torch.no_grad():
                            t0 = time.perf_counter()
                            dist, val = net(x, mask); actions = dist.sample(); lp = dist.log_prob(actions)
                            latency = (time.perf_counter() - t0) * 1000
                        # Capture decision labels and state BEFORE stepping/cycling the hand.
                        now = time.perf_counter()
                        if now - last_publish >= .25:
                            frames = []
                            probs = dist.probs.numpy()
                            for i, arena in enumerate(arenas[:16]):
                                f = arena.frame(); slots = probs[i, 1:].reshape(4, 32, 18)
                                slot = (int(actions[i]) - 1) // 576 if actions[i] else int(slots.sum((1, 2)).argmax())
                                f.update(action=int(actions[i]), confidence=[*slots.sum((1, 2)).tolist(), float(probs[i, 0])],
                                         heat=slots[slot].tolist(), heat_card=f['hand'][slot], latency_ms=latency,
                                         decision_generation=generation)
                                frames.append(f)
                            self.update(arenas=frames, steps=total + t * B, rollout_step=t + 1)
                            last_publish = now
                        results = list(pool.map(lambda pair: pair[0].step(pair[1]), zip(arenas, actions.tolist())))
                        r, d, completed = zip(*results)
                        recent.extend(c for c in completed if c is not None); recent = recent[-100:]
                        buffer.append((x, mask, actions, lp, val, torch.tensor(r), torch.tensor(d, dtype=torch.float32)))
                        delay = .5 / self.pace - (time.perf_counter() - tick_start) if self.pace > 0 else 0
                        deadline = time.perf_counter() + max(0, delay)
                        while time.perf_counter() < deadline and not self.stopping and not self.paused:
                            time.sleep(max(0, min(.05, deadline - time.perf_counter())))
                    with torch.no_grad():
                        obs, masks = zip(*(a.observation() for a in arenas))
                        _, last_val = net(torch.from_numpy(np.stack(obs)), torch.from_numpy(np.stack(masks)))
                    X, M, A, LP, V, R, D = [torch.stack(parts) for parts in zip(*buffer)]
                    adv = torch.zeros(T, B); gae = torch.zeros(B)
                    for t in reversed(range(T)):
                        next_val = last_val if t == T - 1 else V[t + 1]
                        delta = R[t] + .99 * next_val * (1 - D[t]) - V[t]
                        gae = delta + .99 * .95 * (1 - D[t]) * gae
                        adv[t] = gae
                    returns = (adv + V).flatten()
                    x, m = X.flatten(0, 1), M.flatten(0, 1)
                    actions, old_lp = A.flatten(), LP.flatten()
                    adv = adv.flatten(); adv = (adv - adv.mean()) / (adv.std(unbiased=False) + 1e-8)
                    losses = []
                    for _ in range(4):
                        for idx in torch.randperm(B * T).split(256):
                            dist, value = net(x[idx], m[idx]); logp = dist.log_prob(actions[idx])
                            ratio = (logp - old_lp[idx]).exp()
                            policy_loss = -torch.minimum(ratio * adv[idx], ratio.clamp(.8, 1.2) * adv[idx]).mean()
                            value_loss = .5 * (value - returns[idx]).square().mean()
                            entropy = dist.entropy().mean()
                            loss = policy_loss + .5 * value_loss - .01 * entropy
                            if not torch.isfinite(loss):
                                raise RuntimeError('Non-finite PPO loss; stopped without replacing prior checkpoints.')
                            opt.zero_grad(); loss.backward(); torch.nn.utils.clip_grad_norm_(net.parameters(), .5); opt.step()
                            losses.append((policy_loss.item(), value_loss.item(), entropy.item()))
                    generation += 1; total += B * T
                    row = {'generation': generation, 'steps': total,
                           'mean_return': float(np.mean([r['return'] for r in recent])) if recent else None,
                           'win_rate': float(np.mean([r['winner'] == 0 for r in recent])) if recent else None,
                           'episodes': sum(a.episodes for a in arenas), 'sps': B * T / (time.perf_counter() - start),
                           'policy_loss': float(np.mean([l[0] for l in losses])),
                           'value_loss': float(np.mean([l[1] for l in losses])),
                           'entropy': float(np.mean([l[2] for l in losses]))}
                    history.append(row)
                    atomic_json(path / 'history.json', history)
                    self.update(**row, history=history)
                    if generation % cfg['save_every'] == 0 or self.save_requested or self.stopping:
                        save()
                save()
            self.update(status='stopped' if self.stopping else 'completed')
        except Exception as exc:
            (path / 'error.log').write_text(traceback.format_exc())
            self.update(status='error', error=str(exc))
        finally:
            atomic_json(path / 'status.json', {k: v for k, v in self.snapshot().items() if k not in ('arenas', 'history')})
