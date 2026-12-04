"""Compact policy network, trained from blank weights (PS-AI-02 limit: < 10M parameters).

Input : current frame + previous frame (6 x H x W, 0..1), plus elixir (0..10)/10.
Output: card logits (0 = wait, 1..4 = hand slot) and tile logits over the arena grid.
"""
from __future__ import annotations

import torch
from torch import nn

IN_H, IN_W = 288, 128          # model input, same aspect as the phone screen
GRID_W, GRID_H = 18, 32        # Clash Royale arena tiles
N_CARDS = 5                    # wait + 4 slots


def block(cin: int, cout: int, stride: int) -> nn.Sequential:
    return nn.Sequential(
        nn.Conv2d(cin, cout, 3, stride, 1, bias=False), nn.BatchNorm2d(cout), nn.SiLU(inplace=True),
        nn.Conv2d(cout, cout, 3, 1, 1, bias=False), nn.BatchNorm2d(cout), nn.SiLU(inplace=True),
    )


class Policy(nn.Module):
    def __init__(self, width: int = 48):
        super().__init__()
        w = width
        self.trunk = nn.Sequential(            # 288x128 -> 18x8
            block(6, w, 2), block(w, 2 * w, 2), block(2 * w, 4 * w, 2), block(4 * w, 4 * w, 2),
        )
        feat = 4 * w
        # tile head: upsample the spatial map to the 32x18 arena grid
        self.tile_head = nn.Sequential(
            nn.Conv2d(feat + 1, feat, 3, 1, 1), nn.SiLU(inplace=True),
            nn.Upsample(size=(GRID_H, GRID_W), mode="bilinear", align_corners=False),
            nn.Conv2d(feat, 64, 3, 1, 1), nn.SiLU(inplace=True),
            nn.Conv2d(64, N_CARDS - 1, 1),       # one tile map per card slot
        )
        self.card_head = nn.Sequential(
            nn.AdaptiveAvgPool2d(1), nn.Flatten(), nn.Linear(feat, 256), nn.SiLU(inplace=True),
        )
        self.card_out = nn.Linear(256 + 1, N_CARDS)

    def forward(self, frames: torch.Tensor, elixir: torch.Tensor):
        x = self.trunk(frames)                                   # B,F,18,8
        e = elixir.view(-1, 1, 1, 1)
        tiles = self.tile_head(torch.cat([x, e.expand(-1, 1, *x.shape[2:])], 1))  # B,4,32,18
        card = self.card_out(torch.cat([self.card_head(x), elixir.view(-1, 1)], 1))
        return card, tiles.flatten(2)                            # (B,5), (B,4,576)


def n_params(m: nn.Module) -> int:
    return sum(p.numel() for p in m.parameters())


if __name__ == "__main__":
    m = Policy()
    card, tiles = m(torch.zeros(2, 6, IN_H, IN_W), torch.zeros(2))
    print(f"params: {n_params(m):,}  (limit 10,000,000)  card {tuple(card.shape)}  tiles {tuple(tiles.shape)}")
