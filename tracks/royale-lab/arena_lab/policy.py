"""Custom compact actor-critic. Every layer starts from random PyTorch initialization."""
import torch
from torch import nn


class ArenaPolicy(nn.Module):
    def __init__(self, obs_dim, actions=2305):
        super().__init__()
        self.obs_dim, self.actions = obs_dim, actions
        self.encoder = nn.Sequential(nn.Linear(obs_dim, 256), nn.LayerNorm(256), nn.Tanh(),
                                     nn.Linear(256, 256), nn.Tanh())
        self.actor = nn.Linear(256, actions)
        self.critic = nn.Linear(256, 1)
        nn.init.orthogonal_(self.actor.weight, gain=0.01)
        nn.init.zeros_(self.actor.bias)

    def forward(self, obs, mask):
        h = self.encoder(obs)
        logits = self.actor(h).masked_fill(~mask, -1e9)
        return torch.distributions.Categorical(logits=logits), self.critic(h).squeeze(-1)

    @property
    def parameter_count(self):
        return sum(p.numel() for p in self.parameters())
