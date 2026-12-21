"""Turn parsed snapshots into fixed-size numpy arrays.

Layout of one snapshot (side 0 = p1, side 1 = p2):
  ints   [2, 6, N_INT]   categorical ids: species, item, ability, tera, move x4
  mon_f  [2, 6, N_MONF]  hp, fainted, active, revealed, terastallized, status x6, boosts x7
  side_f [2, N_SIDEF]    hazards / screens / tailwind (scaled to [0,1]), tera used
  field_f [N_FIELDF]     weather x4, terrain x4, trick room, turn / 50

Imitation learning adds, per battle:
  decisions  (snapshot row, side, action) for each choice parse.py could read
  hind       [2, 6, N_HIND] ids each side revealed about its own team over the
             battle (item, ability, move x4), standing in for private knowledge
Actions (N_ACTIONS = 14), from the acting side's point of view:
  0-3   use move k of the active Pokémon (k indexes its move columns)
  4-7   the same, terastallizing
  8-13  switch to team-preview slot j
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable

import numpy as np

from .parse import (BOOSTS, MAX_MOVES, NONE, SIDE_COND_MAX, SIDE_CONDS, STATUSES, TERRAINS, UNK, WEATHERS,
                    Decision, ParsedBattle, Snapshot)

PAD = "<pad>"
SPECIAL = [PAD, UNK, NONE]  # ids 0, 1, 2 in every vocab
CATEGORIES = ["species", "item", "ability", "type", "move"]

# column -> vocab category
INT_COLS = ["species", "item", "ability", "type"] + ["move"] * MAX_MOVES
N_INT = len(INT_COLS)
N_MONF = 5 + len(STATUSES) + len(BOOSTS)
N_SIDEF = len(SIDE_CONDS) + 1
N_FIELDF = len(WEATHERS) + len(TERRAINS) + 2

HIND_COLS = [1, 2, 4, 5, 6, 7]  # INT_COLS columns that hindsight fills: item, ability, moves
N_HIND = len(HIND_COLS)
N_ACTIONS = 2 * MAX_MOVES + 6
A_MOVE, A_TERA, A_SWITCH = 0, MAX_MOVES, 2 * MAX_MOVES


class Vocab:
    """Grows as new strings appear; ids 0-2 are PAD / UNK / NONE."""

    def __init__(self, tokens: list[str] | None = None) -> None:
        self.itos = list(tokens) if tokens else list(SPECIAL)
        self.stoi = {s: i for i, s in enumerate(self.itos)}
        self.counts: Counter[str] = Counter()

    def add(self, s: str) -> int:
        self.counts[s] += 1
        i = self.stoi.get(s)
        if i is None:
            i = self.stoi[s] = len(self.itos)
            self.itos.append(s)
        return i

    def index(self, s: str) -> int:
        """Id for s without counting it (hindsight tokens shouldn't change UNK filtering)."""
        i = self.stoi.get(s)
        if i is None:
            i = self.stoi[s] = len(self.itos)
            self.itos.append(s)
        return i

    def __len__(self) -> int:
        return len(self.itos)


def fill_snapshot(s: Snapshot, lookup: Callable[[str, str], int], ints: np.ndarray, mon_f: np.ndarray,
                  side_f: np.ndarray, field_f: np.ndarray) -> None:
    """Write one snapshot into zeroed arrays shaped [2,6,N_INT], [2,6,N_MONF], [2,N_SIDEF], [N_FIELDF].

    lookup(category, token) -> id. The dataset builder grows a Vocab with it; live play
    looks tokens up in a fixed vocab.
    """
    for si in range(2):
        for mi, m in enumerate(s.sides[si]):
            row = ints[si, mi]
            row[0] = lookup("species", m["species"])
            row[1] = lookup("item", m["item"])
            row[2] = lookup("ability", m["ability"])
            row[3] = lookup("type", m["tera"] or NONE)
            for k, mv in enumerate(m["moves"]):
                row[4 + k] = lookup("move", mv)
            f = mon_f[si, mi]
            f[0] = m["hp"]
            f[1] = m["fainted"]
            f[2] = m["active"]
            f[3] = m["revealed"]
            f[4] = m["tera"] is not None
            if m["status"] in STATUSES:
                f[5 + STATUSES.index(m["status"])] = 1
            for stat, v in m["boosts"].items():
                if stat in BOOSTS:
                    f[5 + len(STATUSES) + BOOSTS.index(stat)] = v / 6
        for c, v in s.side_conds[si].items():
            side_f[si, SIDE_CONDS.index(c)] = v / SIDE_COND_MAX.get(c, 1)
        side_f[si, -1] = s.tera_used[si]
    if s.weather in WEATHERS:
        field_f[WEATHERS.index(s.weather)] = 1
    if s.terrain in TERRAINS:
        field_f[len(WEATHERS) + TERRAINS.index(s.terrain)] = 1
    field_f[-2] = s.trick_room
    field_f[-1] = min(s.turn, 100) / 50


def action_index(d: Decision, snap: Snapshot, hindsight: tuple[list[dict], list[dict]]) -> int | None:
    """Action id for a decision, or None if it can't be expressed (move not among the 4 known)."""
    if d.switch is not None:
        return A_SWITCH + d.switch
    active = next((i for i, m in enumerate(snap.sides[d.side]) if m["active"]), None)
    if active is None:
        return None
    moves = hindsight[d.side][active]["moves"]
    if d.move not in moves:
        return None
    return (A_TERA if d.tera else A_MOVE) + moves.index(d.move)


def featurize_battle(b: ParsedBattle, vocabs: dict[str, Vocab]) -> dict[str, np.ndarray]:
    T = len(b.snapshots)
    ints = np.zeros((T, 2, 6, N_INT), np.int32)
    mon_f = np.zeros((T, 2, 6, N_MONF), np.float32)
    side_f = np.zeros((T, 2, N_SIDEF), np.float32)
    field_f = np.zeros((T, N_FIELDF), np.float32)
    turn = np.zeros(T, np.int16)

    def lookup(category: str, token: str) -> int:
        return vocabs[category].add(token)

    kind = np.zeros(T, np.int8)
    for t, s in enumerate(b.snapshots):
        turn[t] = s.turn
        kind[t] = s.kind
        fill_snapshot(s, lookup, ints[t], mon_f[t], side_f[t], field_f[t])

    hind = np.zeros((2, 6, N_HIND), np.int32)
    if b.hindsight[0]:
        for si in range(2):
            for mi, h in enumerate(b.hindsight[si]):
                hind[si, mi, 0] = vocabs["item"].index(h["item"])
                hind[si, mi, 1] = vocabs["ability"].index(h["ability"])
                for k, mv in enumerate(h["moves"]):
                    hind[si, mi, 2 + k] = vocabs["move"].index(mv)
    dec = [(d.snap, d.side, a) for d in b.decisions
           if (a := action_index(d, b.snapshots[d.snap], b.hindsight)) is not None]
    dec_arr = np.array(dec, np.int32).reshape(-1, 3)

    return {
        "ints": ints,
        "mon_f": mon_f,
        "side_f": side_f,
        "field_f": field_f,
        "turn": turn,
        "winner": np.full(T, b.winner, np.int8),
        "kind": kind,
        "dec_snap": dec_arr[:, 0],  # battle-local snapshot index
        "dec_side": dec_arr[:, 1].astype(np.int8),
        "dec_action": dec_arr[:, 2].astype(np.int8),
        "hind": hind,               # one per battle, not per snapshot
    }
