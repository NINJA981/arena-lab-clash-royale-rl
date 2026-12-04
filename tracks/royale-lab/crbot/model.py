"""Compact actor-critic from random init. Factored action: card slot (4 + no-op) x arena tile."""
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

from .sim import H, N_CH, VEC_DIM, W, valid_tile_mask, N_CARDS


class PolicyNet(nn.Module):
    def __init__(self, c=32):
        super().__init__()
        self.c1 = nn.Conv2d(N_CH, c, 3, padding=1)
        self.c2 = nn.Conv2d(c, 2 * c, 3, stride=2, padding=1)          # 16x9
        self.c3 = nn.Conv2d(2 * c, 2 * c, 3, padding=1)
        self.fc_g = nn.Linear(2 * c * (H // 2) * ((W + 1) // 2), 128)
        self.fc_v = nn.Sequential(nn.Linear(VEC_DIM, 64), nn.ReLU())
        self.trunk = nn.Sequential(nn.Linear(128 + 64, 256), nn.ReLU())
        self.card_head = nn.Linear(256, 5)
        self.value_head = nn.Linear(256, 1)
        self.ctx = nn.Linear(256, c)
        self.tile_head = nn.Conv2d(c, 4, 3, padding=1)                 # one map per hand slot
        # tile masks per card id, registered as buffer (N_CARDS, H*W)
        self.register_buffer("tile_masks", torch.tensor(
            np.stack([valid_tile_mask(i).reshape(-1) for i in range(N_CARDS)])))

    def forward(self, grid, vec):
        f1 = F.relu(self.c1(grid))
        f = F.relu(self.c3(F.relu(self.c2(f1))))
        h = self.trunk(torch.cat([F.relu(self.fc_g(f.flatten(1))), self.fc_v(vec)], 1))
        ctx = F.relu(self.ctx(h))[:, :, None, None]
        tile_logits = self.tile_head(f1 + ctx).flatten(2)             # B,4,H*W
        return self.card_head(h), tile_logits, self.value_head(h).squeeze(-1)

    def _dists(self, grid, vec, card_mask, hand_cards):
        card_logits, tile_logits, v = self(grid, vec)
        card_logits = card_logits.masked_fill(~card_mask, -1e9)
        tmask = self.tile_masks[hand_cards]                            # B,4,H*W
        tile_logits = tile_logits.masked_fill(~tmask, -1e9)
        return card_logits, tile_logits, v

    def act(self, grid, vec, card_mask, hand_cards, action=None, greedy=False):
        """Returns action(card, tile), logp, entropy, value. hand_cards: B,4 long."""
        cl, tl, v = self._dists(grid, vec, card_mask, hand_cards)
        cd = torch.distributions.Categorical(logits=cl)
        if action is None:
            card = cl.argmax(-1) if greedy else cd.sample()
        else:
            card = action[:, 0]
        slot = card.clamp(max=3)
        tsel = tl[torch.arange(len(card)), slot]
        td = torch.distributions.Categorical(logits=tsel)
        if action is None:
            tile = tsel.argmax(-1) if greedy else td.sample()
        else:
            tile = action[:, 1]
        play = (card < 4).float()
        logp = cd.log_prob(card) + play * td.log_prob(tile)
        ent = cd.entropy() + play * td.entropy()
        return torch.stack([card, tile], 1), logp, ent, v


def hand_tensor(sims):
    return torch.tensor([s.players[0].hand for s in sims], dtype=torch.long)


def n_params(m):
    return sum(p.numel() for p in m.parameters())
