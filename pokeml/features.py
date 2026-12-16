"""Turn parsed snapshots into fixed-size numpy arrays.

Layout of one snapshot (side 0 = p1, side 1 = p2):
  ints   [2, 6, N_INT]   categorical ids: species, item, ability, tera, move x4
  mon_f  [2, 6, N_MONF]  hp, fainted, active, revealed, terastallized, status x6, boosts x7
  side_f [2, N_SIDEF]    hazards / screens / tailwind (scaled to [0,1]), tera used
  field_f [N_FIELDF]     weather x4, terrain x4, trick room, turn / 50
"""

from __future__ import annotations

from collections import Counter

import numpy as np

from .parse import BOOSTS, MAX_MOVES, NONE, SIDE_COND_MAX, SIDE_CONDS, STATUSES, TERRAINS, UNK, WEATHERS, ParsedBattle

PAD = "<pad>"
SPECIAL = [PAD, UNK, NONE]  # ids 0, 1, 2 in every vocab
CATEGORIES = ["species", "item", "ability", "type", "move"]

# column -> vocab category
INT_COLS = ["species", "item", "ability", "type"] + ["move"] * MAX_MOVES
N_INT = len(INT_COLS)
N_MONF = 5 + len(STATUSES) + len(BOOSTS)
N_SIDEF = len(SIDE_CONDS) + 1
N_FIELDF = len(WEATHERS) + len(TERRAINS) + 2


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

    def __len__(self) -> int:
        return len(self.itos)


def featurize_battle(b: ParsedBattle, vocabs: dict[str, Vocab]) -> dict[str, np.ndarray]:
    T = len(b.snapshots)
    ints = np.zeros((T, 2, 6, N_INT), np.int32)
    mon_f = np.zeros((T, 2, 6, N_MONF), np.float32)
    side_f = np.zeros((T, 2, N_SIDEF), np.float32)
    field_f = np.zeros((T, N_FIELDF), np.float32)
    turn = np.zeros(T, np.int16)

    for t, s in enumerate(b.snapshots):
        turn[t] = s.turn
        for si in range(2):
            for mi, m in enumerate(s.sides[si]):
                row = ints[t, si, mi]
                row[0] = vocabs["species"].add(m["species"])
                row[1] = vocabs["item"].add(m["item"])
                row[2] = vocabs["ability"].add(m["ability"])
                row[3] = vocabs["type"].add(m["tera"] or NONE)
                for k, mv in enumerate(m["moves"]):
                    row[4 + k] = vocabs["move"].add(mv)
                f = mon_f[t, si, mi]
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
                side_f[t, si, SIDE_CONDS.index(c)] = v / SIDE_COND_MAX.get(c, 1)
            side_f[t, si, -1] = s.tera_used[si]
        if s.weather in WEATHERS:
            field_f[t, WEATHERS.index(s.weather)] = 1
        if s.terrain in TERRAINS:
            field_f[t, len(WEATHERS) + TERRAINS.index(s.terrain)] = 1
        field_f[t, -2] = s.trick_room
        field_f[t, -1] = min(s.turn, 100) / 50

    return {
        "ints": ints,
        "mon_f": mon_f,
        "side_f": side_f,
        "field_f": field_f,
        "turn": turn,
        "winner": np.full(T, b.winner, np.int8),
    }
