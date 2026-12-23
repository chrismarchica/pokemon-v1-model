"""A poke-env player driven by a trained PolicyNet.

    player = PolicyPlayer.from_checkpoint("checkpoints/policy", battle_format="gen9ou", team=TeamPool("test"))

At each decision it builds the training-style snapshot (live.py), fills its own
side with its real team (the live counterpart of the hindsight used in training),
masks the logits with what the server allows, then plays the best action
(or samples, with temperature > 0).
"""

from __future__ import annotations

import asyncio
import copy
from collections import Counter
from pathlib import Path

import numpy as np
import torch
from poke_env.battle import AbstractBattle, Pokemon

from .features import A_SWITCH, A_TERA, MAX_MOVES, N_ACTIONS, NONE
from .live import LivePlayer, encode
from .parse import ParseError, Snapshot, _match_slot, to_id
from .policy import PolicyNet, load_policy


def own_slots(battle: AbstractBattle, side) -> list[Pokemon | None]:
    """poke-env's Pokémon for each team-preview slot of parse's Side (None if no match)."""
    slots: list[Pokemon | None] = [None] * 6
    for key, mon in battle.team.items():
        nick = key.partition(": ")[2]
        slot = side.nick.get(nick)
        if slot is None:
            for name in (mon.species, mon.base_species):
                try:
                    slot = _match_slot(side, name)
                    break
                except ParseError:
                    pass
        if slot is not None and slots[slot] is None:
            slots[slot] = mon
    return slots


def with_private(snap: Snapshot, me: int, slots: list[Pokemon | None]) -> tuple[Snapshot, list[list[str]]]:
    """Copy of snap with our side's items, abilities and moves known; returns move ids per slot."""
    snap = copy.deepcopy(snap)
    move_ids: list[list[str]] = []
    for m, mon in zip(snap.sides[me], slots):
        if mon is None:
            move_ids.append(list(m["moves"]))
            continue
        if m["item"] != NONE:  # keep "knocked off" from the public state
            m["item"] = to_id(mon.item) if mon.item and mon.item != "unknown_item" else NONE
        if mon.ability:
            m["ability"] = to_id(mon.ability)
        m["moves"] = [to_id(mv) for mv in list(mon.moves)[:MAX_MOVES]]
        move_ids.append(m["moves"])
    return snap, move_ids


class PolicyPlayer(LivePlayer):
    def __init__(self, *args, model: PolicyNet, vocab: dict, device: str = "cpu", temperature: float = 0.0,
                 delay: float = 0.0, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.model, self.vocab, self.device, self.temperature = model, vocab, torch.device(device), temperature
        self.delay = delay  # seconds to wait before sending each choice, so people can watch
        self.fallbacks = 0  # decisions made without the model (parse failure, nothing legal in the mask)
        self.fallback_reasons: Counter[str] = Counter()

    @classmethod
    def from_checkpoint(cls, ckpt_dir: str | Path, device: str = "cpu", **kwargs) -> "PolicyPlayer":
        model, vocab = load_policy(Path(ckpt_dir), device)
        return cls(model=model, vocab=vocab, device=device, **kwargs)

    def legal(self, battle: AbstractBattle, active_moves: list[str], slots: list[Pokemon | None]) -> np.ndarray:
        mask = np.zeros(N_ACTIONS, bool)
        avail = {m.id: m for m in battle.available_moves}
        for k, mv in enumerate(active_moves[:MAX_MOVES]):
            if mv in avail:
                mask[k] = True
                mask[A_TERA + k] = bool(battle.can_tera)
        switches = set(map(id, battle.available_switches))
        for j, mon in enumerate(slots):
            mask[A_SWITCH + j] = mon is not None and id(mon) in switches
        return mask

    def choose_move(self, battle: AbstractBattle):
        order = self.decide(battle)
        return self._after_delay(order) if self.delay > 0 else order

    async def _after_delay(self, order):
        await asyncio.sleep(self.delay)
        return order

    def observe(self, battle: AbstractBattle) -> tuple[dict[str, np.ndarray], tuple] | None:
        """Model inputs (numpy, batch axis 1, exact legal mask) and a plan for order(); None if unusable."""
        try:
            snap = self.snapshot(battle)
        except ParseError as e:
            self.fallback_reasons[f"parse error: {e}"[:80]] += 1
            return None
        me = self.me(battle)
        side = self.live[battle.battle_tag].state.sides[me]
        slots = own_slots(battle, side)
        snap, move_ids = with_private(snap, me, slots)
        active = next((i for i, m in enumerate(snap.sides[me]) if m["active"]), None)
        mask = self.legal(battle, move_ids[active] if active is not None else [], slots)
        if not mask.any():  # e.g. only Struggle or a recharge turn is available
            self.fallback_reasons["no legal action: " + ",".join(sorted(m.id for m in battle.available_moves))] += 1
            return None
        x = encode(snap, self.vocab, me)
        forced = any(battle.force_switch) if isinstance(battle.force_switch, list) else bool(battle.force_switch)
        x["kind"] = np.array([1 if forced else 0], np.int64)
        x["mask"] = mask[None]
        return x, (slots, move_ids, active)

    def order(self, battle: AbstractBattle, a: int, plan: tuple):
        """The poke-env order for action index a."""
        slots, move_ids, active = plan
        if a >= A_SWITCH:
            return self.create_order(slots[a - A_SWITCH])
        move = {m.id: m for m in battle.available_moves}[move_ids[active][a % MAX_MOVES]]
        return self.create_order(move, terastallize=a >= A_TERA)

    def pick(self, logits: torch.Tensor) -> int:
        if self.temperature > 0:
            return int(torch.multinomial(torch.softmax(logits / self.temperature, -1), 1))
        return int(logits.argmax())

    def decide(self, battle: AbstractBattle):
        obs = self.observe(battle)
        if obs is None:
            self.fallbacks += 1
            return self.choose_random_move(battle)
        x, plan = obs
        with torch.no_grad():
            logits, _ = self.model({k: torch.from_numpy(v).to(self.device) for k, v in x.items()})
        return self.order(battle, self.pick(logits[0].float()), plan)
