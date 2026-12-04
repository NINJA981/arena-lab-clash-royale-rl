"""RoyaleSim-only adapter. Never falls back to the mock engine."""
import copy
import numpy as np
from royalegym import (make_env, CombinedReward, TowerHPReward, WinLossReward,
                       PushOpponent, RandomLegalOpponent)
from royalegym.opponents import DefendOpponent, FirstAffordableOpponent, PatientOpponent
from royalegym.state_mutator import DefaultStateMutator

DECK = ['Giant', 'Knight', 'Archer', 'Musketeer', 'Fireball', 'Arrows', 'Minions', 'Zap']

# 'arena1' mirrors the real phones: a new account's starter deck at its real card levels
# (commons 1, Knight upgraded to 2, rares 3) and level-1 crown towers (King 2400, princess
# 1400), as Training Camp shows at Arena 1. 'classic' is the original level-11 setup.
PROFILES = {
    'classic': {'deck': DECK, 'levels': None, 'tower_level': None},
    'arena1': {'deck': ['Giant', 'Knight', 'Archer', 'Musketeer', 'Fireball', 'Arrows', 'Minions', 'MiniPekka'],
               'levels': [3, 2, 1, 3, 3, 1, 1, 3], 'tower_level': 1},
}


def profile_deck(profile='classic'):
    return PROFILES[profile]['deck']


def features(obs):
    # Preserve every spatial cell and visible vector feature, but don't duplicate masks.
    return np.concatenate([obs['spatial'].reshape(-1), obs['vector'].reshape(-1)]).astype(np.float32)


class Arena:
    def __init__(self, seed, reward='shaped', opponent='scripted', profile='classic'):
        terms = [(WinLossReward(), 1.0)]
        if reward == 'shaped':
            terms.append((TowerHPReward(), 0.3))
        pr = PROFILES[profile]
        kw = {}
        if pr['tower_level'] is not None:
            kw['state_mutator'] = DefaultStateMutator(decks=[pr['deck'], pr['deck']], levels=[pr['levels'], pr['levels']],
                                                      tower_levels=[pr['tower_level'], pr['tower_level']])
        self.env = make_env(engine='rust', deck=pr['deck'], reward=CombinedReward(terms), decision_ms=500, **kw)
        self.rng = np.random.default_rng(seed)
        self.opponent_kind = opponent
        self.mirror = bool(seed % 2)
        self.opponent = self._pick_opponent()
        self.obs, _ = self.env.reset(seed=seed)
        self.cards = {c.card_id: c for c in self.env.engine.cards()}
        self.episode_return = 0.0
        self.episodes = 0

    def observation(self):
        o = self.obs['blue']
        return features(o), o['action_mask'].astype(bool)

    def step(self, action):
        red = self.obs['red']
        other = self.opponent.act(red, red['action_mask'], self.rng)
        obs, rew, term, trunc, info = self.env.step({'blue': int(action), 'red': int(other)})
        self.obs = obs
        self.episode_return += rew['blue']
        done = term['blue'] or trunc['blue']
        result = None
        if done:
            result = {'return': self.episode_return, 'winner': int(info['blue'].get('winner', 2))}
            self.episodes += 1
            self.episode_return = 0.0
            self.obs, _ = self.env.reset(seed=int(self.rng.integers(0, 2**31)))
            if self.opponent_kind == 'mixed':
                self.opponent = self._pick_opponent()
        return float(rew['blue']), done, result

    # 'mixed' draws a new scripted style each match so the policy can't overfit one bot:
    # bridge pusher (either lane), defender, patient elixir-banker, first-affordable spammer
    # and random legal play.
    MIX = ('push', 'push_mirror', 'defend', 'patient', 'first', 'random')

    def _pick_opponent(self, kind=None):
        if self.opponent_kind == 'random':
            return RandomLegalOpponent()
        if self.opponent_kind != 'mixed':
            return PushOpponent(mirror=self.mirror)
        kind = kind or self.MIX[int(self.rng.integers(len(self.MIX)))]
        self.opponent_style = kind
        return {'push': lambda: PushOpponent(), 'push_mirror': lambda: PushOpponent(mirror=True),
                'defend': DefendOpponent, 'patient': PatientOpponent, 'first': FirstAffordableOpponent,
                'random': RandomLegalOpponent}[kind]()

    def frame(self):
        s = self.env.battle_state
        scale = self.env.engine.arena().subtile
        return {'time': s.tick * s.tick_ms / 1000, 'episodes': self.episodes,
                'elixir': [p.elixir_milli / 1000 for p in s.players],
                'crowns': [p.crowns for p in s.players],
                'hand': [self.cards[c].name if c in self.cards else 'Empty' for c in s.players[0].hand],
                'entities': [{'id': e.uid, 'team': e.team, 'x': e.x / scale, 'y': e.y / scale,
                              'hp': e.hp, 'max_hp': e.max_hp, 'tower': e.tower_slot >= 0,
                              'name': self.cards[e.card_id].name if e.card_id in self.cards else 'Tower'}
                             for e in s.entities]}

    def save(self):
        attrs = ['_episode_steps', '_start_tick', '_leak_steps', '_term_sums']
        return {'snapshot': self.env.snapshot(), 'rng': copy.deepcopy(self.rng.bit_generator.state),
                'env_rng': copy.deepcopy(self.env._np_random.bit_generator.state),
                'stats': {k: copy.deepcopy(getattr(self.env, k)) for k in attrs},
                'return': self.episode_return, 'episodes': self.episodes,
                'mirror': getattr(self.opponent, 'mirror', False), 'style': getattr(self, 'opponent_style', None)}

    def restore(self, data):
        self.obs, _ = self.env.reset(options={'snapshot': data['snapshot']})
        self.rng.bit_generator.state = data['rng']
        self.env._np_random.bit_generator.state = data['env_rng']
        for k, v in data['stats'].items():
            setattr(self.env, k, v)
        self.episode_return, self.episodes = data['return'], data['episodes']
        if self.opponent_kind == 'scripted':
            self.opponent = PushOpponent(mirror=data['mirror'])
        elif self.opponent_kind == 'mixed':
            self.opponent = self._pick_opponent(data.get('style'))
