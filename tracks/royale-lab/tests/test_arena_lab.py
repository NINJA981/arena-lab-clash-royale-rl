import tempfile
import unittest
from pathlib import Path

import numpy as np
import torch

from arena_lab import storage
from arena_lab.environment import Arena
from arena_lab.policy import ArenaPolicy
from arena_lab.trainer import Trainer


class LearningContractTests(unittest.TestCase):
    def test_masks_and_snapshot_continuation(self):
        a, b = Arena(7), Arena(7)
        for _ in range(20):
            a.step(int(np.flatnonzero(a.observation()[1])[-1]))
        b.restore(a.save())
        for _ in range(40):
            np.testing.assert_array_equal(a.observation()[0], b.observation()[0])
            mask = a.observation()[1]
            action = int(np.flatnonzero(mask)[-1])
            self.assertEqual(a.step(action), b.step(action))

    def test_masked_policy(self):
        a = Arena(4)
        x, mask = a.observation()
        model = ArenaPolicy(len(x))
        self.assertLess(model.parameter_count, 10_000_000)
        d, v = model(torch.from_numpy(x[None]), torch.from_numpy(mask[None]))
        self.assertTrue(torch.isfinite(v).all())
        self.assertTrue(torch.all(d.probs[0][~torch.from_numpy(mask)] == 0))
        self.assertEqual(d.sample().item(), 0)  # opening deployment lockout

    def test_full_resume_matches_uninterrupted_training(self):
        old_root = storage.RUNS
        with tempfile.TemporaryDirectory() as tmp:
            storage.RUNS = Path(tmp)
            try:
                cfg = dict(name='continuous',total=2,envs=2,rollout=16,seed=42,
                           save_every=1,reward='shaped',opponent='scripted',pace=0)
                a = Trainer();a.start(cfg);a.thread.join(90)
                self.assertEqual(a.snapshot()['status'], 'completed', a.snapshot())
                path = Path(tmp)/'continuous'
                b = Trainer();b.start({**cfg,'name':'resumed'},path/'generation_000001.pt');b.thread.join(90)
                self.assertEqual(b.snapshot()['status'], 'completed', b.snapshot())
                first=torch.load(path/'generation_000002.pt',weights_only=False)
                second=torch.load(Path(tmp)/'resumed'/'generation_000002.pt',weights_only=False)
                for name, weight in first['model'].items():
                    self.assertTrue(torch.equal(weight,second['model'][name]),name)
                self.assertEqual(first['steps'],second['steps'])
                self.assertEqual(first['optimizer']['param_groups'],second['optimizer']['param_groups'])
            finally:
                storage.RUNS=old_root

if __name__=='__main__':unittest.main()
