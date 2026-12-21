"""Policy + value model: picks an action and estimates P(win) from one snapshot.

Built on WinPredictor, so a trained win model's weights load straight in: the
encoder and value head are shared, and two small heads score the actions
(features.py: 0-3 moves, 4-7 moves with Tera, 8-13 switch to team slot j).
Side 0 of the input is the acting player.
"""

from __future__ import annotations

import json
from pathlib import Path

import torch
import torch.nn as nn

from .features import A_MOVE, A_SWITCH, A_TERA, MAX_MOVES, N_ACTIONS
from .model import WinPredictor

NEG = -1e4  # masked logit; finite so fp16 and all-masked rows stay NaN-free


def action_mask(batch: dict[str, torch.Tensor]) -> torch.Tensor:
    """[B, N_ACTIONS] bool: actions the rules allow, judged from side 0's state.

    Moves need a healthy active Pokémon, a known move in that column and a start-of-turn
    decision (kind 0); Tera also needs it unused. Switches go to any other healthy slot.
    Replays don't show trapping or disabled moves, so this is an upper bound; live
    play passes the server's exact mask as batch["mask"] instead.
    """
    if "mask" in batch:
        return batch["mask"]
    ints, mon_f, side_f = batch["ints"], batch["mon_f"], batch["side_f"]
    active = mon_f[:, 0, :, 2] > 0.5                                  # [B,6]
    fainted = mon_f[:, 0, :, 1] > 0.5
    slot = active.float().argmax(-1)                                  # [B]
    moves = ints[torch.arange(len(ints), device=ints.device), 0, slot, 4:4 + MAX_MOVES]  # [B,4]
    can_move = (active & ~fainted).any(-1) & (batch["kind"] == 0)
    move_ok = (moves > 0) & can_move[:, None]
    tera_ok = move_ok & (side_f[:, 0, -1] < 0.5)[:, None]
    switch_ok = ~active & ~fainted
    return torch.cat([move_ok, tera_ok, switch_ok], -1)


class PolicyNet(WinPredictor):
    def __init__(self, vocab_sizes: dict[str, int], d: int = 128, layers: int = 4, heads: int = 4,
                 dropout: float = 0.1) -> None:
        super().__init__(vocab_sizes, d, layers, heads, dropout)
        d_emb = self.mon.move.embedding_dim
        self.move_head = nn.Sequential(nn.LayerNorm(2 * d + d_emb), nn.Linear(2 * d + d_emb, d), nn.GELU(),
                                       nn.Linear(d, 2))  # [plain, with Tera]
        self.switch_head = nn.Sequential(nn.LayerNorm(2 * d), nn.Linear(2 * d, d), nn.GELU(), nn.Linear(d, 1))

    def forward(self, batch: dict[str, torch.Tensor]) -> tuple[torch.Tensor, torch.Tensor]:
        """Returns (masked action logits [B, N_ACTIONS], value logit [B] for P(side 0 wins))."""
        h = self.encode(batch)                                        # [B,14,d]: CLS, field, 6 own, 6 opp
        cls, own = h[:, 0], h[:, 2:8]
        B = h.shape[0]
        active = batch["mon_f"][:, 0, :, 2].float().argmax(-1)        # [B]
        idx = torch.arange(B, device=h.device)
        h_act = own[idx, active]                                      # [B,d]
        mv = self.mon.move(batch["ints"][idx, 0, active, 4:4 + MAX_MOVES])  # [B,4,E]
        q = torch.cat([cls[:, None].expand(-1, MAX_MOVES, -1), h_act[:, None].expand(-1, MAX_MOVES, -1),
                       mv.to(h.dtype)], -1)
        move_logits = self.move_head(q)                               # [B,4,2]
        sw = self.switch_head(torch.cat([cls[:, None].expand(-1, 6, -1), own], -1)).squeeze(-1)  # [B,6]
        logits = torch.cat([move_logits[..., 0], move_logits[..., 1], sw], -1).float()
        logits = logits.masked_fill(~action_mask(batch), NEG)
        value = self.head(cls).squeeze(-1)
        return logits, value


assert (A_MOVE, A_TERA, A_SWITCH, N_ACTIONS) == (0, MAX_MOVES, 2 * MAX_MOVES, 2 * MAX_MOVES + 6)


def load_policy(ckpt_dir: Path, device: torch.device | str = "cpu") -> tuple[PolicyNet, dict]:
    """PolicyNet and its vocab from a train_policy output folder (model.pt, vocab.json, config.json)."""
    ckpt_dir = Path(ckpt_dir)
    cfg = json.loads((ckpt_dir / "config.json").read_text())
    vocab = json.loads((ckpt_dir / "vocab.json").read_text())
    model = PolicyNet(cfg["vocab_sizes"], d=cfg["d"], layers=cfg["layers"])
    model.load_state_dict(torch.load(ckpt_dir / "model.pt", map_location=device))
    return model.to(device).eval(), vocab
