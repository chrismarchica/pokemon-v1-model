"""Win-probability model: a transformer over one battle snapshot.

Tokens: [CLS, field, 6 own mons, 6 opponent mons]. Mon tokens get a side
embedding but no slot position, so the model is invariant to team order.
Side 0 is always "us": the output is P(side 0 wins).
"""

from __future__ import annotations

import torch
import torch.nn as nn

from .features import N_FIELDF, N_MONF, N_SIDEF


class MonEncoder(nn.Module):
    def __init__(self, vocab_sizes: dict[str, int], d: int, d_emb: int = 64) -> None:
        super().__init__()
        self.species = nn.Embedding(vocab_sizes["species"], d_emb, padding_idx=0)
        self.item = nn.Embedding(vocab_sizes["item"], d_emb, padding_idx=0)
        self.ability = nn.Embedding(vocab_sizes["ability"], d_emb, padding_idx=0)
        self.tera = nn.Embedding(vocab_sizes["type"], d_emb, padding_idx=0)
        self.move = nn.Embedding(vocab_sizes["move"], d_emb, padding_idx=0)
        self.proj = nn.Sequential(
            nn.Linear(5 * d_emb + N_MONF, d), nn.GELU(), nn.Linear(d, d),
        )

    def forward(self, ints: torch.Tensor, mon_f: torch.Tensor) -> torch.Tensor:
        # ints: [B, 2, 6, 8], mon_f: [B, 2, 6, N_MONF]
        moves = ints[..., 4:]
        mv = self.move(moves)                                  # [B,2,6,4,E]
        n = (moves > 0).sum(-1, keepdim=True).clamp(min=1)
        mv = mv.sum(-2) / n                                    # mean of revealed moves
        x = torch.cat([
            self.species(ints[..., 0]), self.item(ints[..., 1]), self.ability(ints[..., 2]),
            self.tera(ints[..., 3]), mv, mon_f,
        ], -1)
        return self.proj(x)                                    # [B,2,6,d]


class WinPredictor(nn.Module):
    def __init__(self, vocab_sizes: dict[str, int], d: int = 128, layers: int = 4, heads: int = 4,
                 dropout: float = 0.1) -> None:
        super().__init__()
        self.mon = MonEncoder(vocab_sizes, d)
        self.side_emb = nn.Parameter(torch.randn(2, d) * 0.02)
        self.cls = nn.Parameter(torch.randn(d) * 0.02)
        self.field = nn.Sequential(nn.Linear(N_FIELDF + 2 * N_SIDEF, d), nn.GELU(), nn.Linear(d, d))
        layer = nn.TransformerEncoderLayer(d, heads, 4 * d, dropout, activation="gelu",
                                           batch_first=True, norm_first=True)
        self.encoder = nn.TransformerEncoder(layer, layers, enable_nested_tensor=False)
        self.head = nn.Sequential(nn.LayerNorm(d), nn.Linear(d, d), nn.GELU(), nn.Linear(d, 1))

    def encode(self, batch: dict[str, torch.Tensor]) -> torch.Tensor:
        B = batch["ints"].shape[0]
        mons = self.mon(batch["ints"], batch["mon_f"]) + self.side_emb[None, :, None]  # [B,2,6,d]
        field = self.field(torch.cat([batch["field_f"], batch["side_f"].flatten(1)], -1))
        tokens = torch.cat([self.cls.expand(B, 1, -1), field[:, None], mons.flatten(1, 2)], 1)
        return self.encoder(tokens)                            # [B,14,d]

    def forward(self, batch: dict[str, torch.Tensor]) -> torch.Tensor:
        return self.head(self.encode(batch)[:, 0]).squeeze(-1)  # logit P(side 0 wins)
