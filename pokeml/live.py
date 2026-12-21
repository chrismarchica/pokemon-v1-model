"""Features for live battles on a Showdown server, matching the training data.

Instead of rebuilding the state from poke-env's battle objects, which follow
different rules (poke-env fills in an ability when only one is possible, for
example), every protocol line the player receives goes through the same
parse.BattleState that built the training shards. Live features and replay
features therefore come from one code path.

Two views of a battle:
  * public:  what a spectator would know, from the bot's side, laid out like the
             training data (features() -> arrays with side 0 = the bot).
  * private: the bot's own full team (moves, item, ability, Tera type, exact HP),
             which replays hide. Kept separately for the policy model (step 2).

    class MyBot(LivePlayer):
        def choose_move(self, battle):
            x = self.features(battle, vocab)     # dict of [1, ...] arrays
            ...
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from poke_env.battle import AbstractBattle
from poke_env.player import Player

from .features import N_FIELDF, N_INT, N_MONF, N_SIDEF, fill_snapshot
from .parse import BattleState, ParseError, Snapshot, to_id


@dataclass
class LiveBattle:
    """One battle's protocol log and the parser state built from it."""
    state: BattleState = field(default_factory=BattleState)
    log: list[str] = field(default_factory=list)
    error: str | None = None  # set once the parser fails; the battle then has no features

    def feed(self, line: str) -> None:
        self.log.append(line)
        if self.error or not line.startswith("|") or len(line) < 2:
            return
        try:
            self.state.handle(line[1:].split("|"))
        except (ParseError, IndexError, ValueError, KeyError) as e:
            self.error = f"{e!r} on line {line!r}"


def snapshot(lb: LiveBattle, turn: int) -> Snapshot:
    """The public state right now, sides as p1, p2 (like parse.py)."""
    if lb.error:
        raise ParseError(lb.error)
    if lb.state.sides is None:
        raise ParseError("battle has not started")
    return lb.state._snapshot(turn)


_STOI: dict[int, tuple[dict, dict]] = {}


def _stoi(vocab: dict[str, list[str]]) -> dict[str, dict[str, int]]:
    """token -> id per category, built once per vocab object."""
    hit = _STOI.get(id(vocab))
    if hit is None or hit[0] is not vocab:
        hit = _STOI[id(vocab)] = (vocab, {c: {s: i for i, s in enumerate(v)} for c, v in vocab.items()})
    return hit[1]


def encode(snap: Snapshot, vocab: dict[str, list[str]], me: int) -> dict[str, np.ndarray]:
    """Arrays for one snapshot with a batch axis of 1, flipped so side 0 is player `me` (0 = p1).

    vocab: the training vocab (checkpoint vocab.json), category -> list of tokens.
    Tokens it doesn't know become UNK, as in training.
    """
    stoi = _stoi(vocab)
    ints = np.zeros((2, 6, N_INT), np.int64)
    mon_f = np.zeros((2, 6, N_MONF), np.float32)
    side_f = np.zeros((2, N_SIDEF), np.float32)
    field_f = np.zeros(N_FIELDF, np.float32)
    fill_snapshot(snap, lambda c, tok: stoi[c].get(tok, 1), ints, mon_f, side_f, field_f)
    if me == 1:
        ints, mon_f, side_f = ints[::-1], mon_f[::-1], side_f[::-1]
    return {"ints": ints[None].copy(), "mon_f": mon_f[None].copy(), "side_f": side_f[None].copy(),
            "field_f": field_f[None], "turn": np.array([snap.turn], np.int64)}


def private_team(battle: AbstractBattle) -> list[dict]:
    """The bot's own six Pokémon as the server's request describes them."""
    team = []
    for mon in battle.team.values():
        team.append({
            "species": to_id(mon.species),
            "hp": mon.current_hp_fraction,
            "item": mon.item or None,
            "ability": mon.ability,
            "tera": mon.tera_type.name.lower() if mon.tera_type else None,
            "moves": list(mon.moves),
            "stats": dict(mon.stats or {}),
            "active": mon.active,
        })
    return team


class LivePlayer(Player):
    """A poke-env Player that tracks every battle with parse.BattleState.

    Lines are fed before poke-env handles the message, so when choose_move runs
    the current turn's events are already in the state.
    """

    def __init__(self, *args, keep_finished: bool = False, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.live: dict[str, LiveBattle] = {}
        self.keep_finished = keep_finished  # keep logs after the battle (for tests)

    async def _handle_battle_message(self, split_messages: list[list[str]]) -> None:
        tag = split_messages[0][0].lstrip(">").strip()
        if tag.startswith("battle-"):
            lb = self.live.setdefault(tag, LiveBattle())
            for parts in split_messages[1:]:
                if parts:
                    lb.feed("|".join(parts))
        await super()._handle_battle_message(split_messages)

    def _battle_finished_callback(self, battle: AbstractBattle) -> None:
        if not self.keep_finished:
            self.live.pop(battle.battle_tag, None)
        super()._battle_finished_callback(battle)

    def me(self, battle: AbstractBattle) -> int:
        return 0 if battle.player_role == "p1" else 1

    def snapshot(self, battle: AbstractBattle) -> Snapshot:
        return snapshot(self.live[battle.battle_tag], battle.turn)

    def features(self, battle: AbstractBattle, vocab: dict[str, list[str]]) -> dict[str, np.ndarray]:
        return encode(self.snapshot(battle), vocab, self.me(battle))
