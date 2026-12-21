"""Parse Pokemon Showdown replay logs into per-turn state snapshots.

A snapshot is taken at every ``|turn|N`` line: the moment both players are
about to choose an action. It holds only public (spectator-visible) info:
species seen at team preview, HP, status, boosts, and whatever moves, items,
abilities and tera types have been revealed so far.

Each player's choices are recorded as Decisions:
  * turn decisions: the first move or switch a side makes after ``|turn|N``
    (kind 0, using that turn's snapshot). Unknown when the side couldn't act
    (``|cant|``, fainted first) or the move was called by another (``[from]``).
  * switch decisions: a switch in the middle or at the end of a turn, after a
    faint, U-turn, Eject Button and so on. These get their own snapshot
    (kind 1) taken just before the switch line.
ParsedBattle.hindsight holds what each side revealed about its own team over
the whole battle, which stands in for the player's private knowledge.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

STATUSES = ["brn", "par", "slp", "frz", "psn", "tox"]
BOOSTS = ["atk", "def", "spa", "spd", "spe", "accuracy", "evasion"]
WEATHERS = ["sunnyday", "raindance", "sandstorm", "snow"]
WEATHER_ALIASES = {"desolateland": "sunnyday", "primordialsea": "raindance", "hail": "snow", "snowscape": "snow"}
TERRAINS = ["electricterrain", "grassyterrain", "psychicterrain", "mistyterrain"]
SIDE_CONDS = ["stealthrock", "spikes", "toxicspikes", "stickyweb", "reflect", "lightscreen", "auroraveil", "tailwind"]
SIDE_COND_MAX = {"spikes": 3, "toxicspikes": 2}

UNK = "<unk>"    # not revealed yet
NONE = "<none>"  # known to be absent (e.g. item knocked off)
MAX_MOVES = 4

_id_re = re.compile(r"[^a-z0-9]")


def to_id(s: str) -> str:
    """Showdown-style id: 'Heavy-Duty Boots' -> 'heavydutyboots'."""
    return _id_re.sub("", s.lower())


@dataclass
class Mon:
    species: str
    hp: float = 1.0
    status: str | None = None
    fainted: bool = False
    revealed: bool = False  # has been on the field
    item: str = UNK
    ability: str = UNK
    tera: str | None = None
    moves: list[str] = field(default_factory=list)
    boosts: dict[str, int] = field(default_factory=dict)
    first_item: str = UNK  # first item ever revealed (survives Knock Off), for hindsight


@dataclass
class Side:
    mons: list[Mon]
    active: int | None = None
    conds: dict[str, int] = field(default_factory=dict)
    tera_used: bool = False
    nick: dict[str, int] = field(default_factory=dict)  # nickname -> slot


@dataclass
class Snapshot:
    turn: int
    sides: tuple[list[dict], list[dict]]  # per side, 6 mon dicts
    side_conds: tuple[dict, dict]
    tera_used: tuple[bool, bool]
    weather: str | None
    terrain: str | None
    trick_room: bool
    kind: int = 0  # 0 = start of turn, 1 = mid-turn switch decision


@dataclass
class Decision:
    snap: int           # index into ParsedBattle.snapshots
    side: int           # 0 = p1, 1 = p2
    move: str | None    # move id, or None for a switch
    tera: bool = False  # terastallized with this move
    switch: int | None = None  # team-preview slot switched to


@dataclass
class ParsedBattle:
    snapshots: list[Snapshot]
    winner: int  # 0 = p1, 1 = p2
    decisions: list[Decision] = field(default_factory=list)
    hindsight: tuple[list[dict], list[dict]] = ([], [])  # per side, 6 x {item, ability, moves}


class ParseError(Exception):
    pass


def tags_from(tags: list[str]) -> bool:
    """True if a line was caused by something else ('[from] ...'), not chosen."""
    return any(t.startswith("[from]") for t in tags)


def _species_from_details(details: str) -> str:
    return details.split(",")[0].strip()


def _match_slot(side: Side, species: str) -> int:
    """Find the team-preview slot for a species seen on switch-in."""
    sid = to_id(species)
    base = to_id(species.split("-")[0])
    for i, m in enumerate(side.mons):
        if to_id(m.species) == sid:
            return i
    for i, m in enumerate(side.mons):  # preview showed e.g. 'Urshifu-*'
        p = m.species
        if p.endswith("-*") and sid.startswith(to_id(p[:-2])):
            return i
    for i, m in enumerate(side.mons):  # forme differs between preview and switch
        if to_id(m.species.split("-")[0]) == base:
            return i
    raise ParseError(f"species {species!r} not in team {[m.species for m in side.mons]}")


def _set_item(mon: Mon, item: str) -> None:
    mon.item = item
    if mon.first_item == UNK:
        mon.first_item = item


def _parse_hp(hp_status: str) -> tuple[float, str | None, bool]:
    parts = hp_status.split()
    if not parts:
        raise ParseError("empty hp")
    if parts[0] == "0":
        return 0.0, None, True
    cur, _, mx = parts[0].partition("/")
    cur, mx = cur.rstrip("abcdefghijklmnopqrstuvwxyz"), mx.rstrip("abcdefghijklmnopqrstuvwxyz")  # e.g. '50/100y'
    hp = float(cur) / float(mx) if mx else float(cur) / 100.0
    status = parts[1] if len(parts) > 1 and parts[1] in STATUSES else None
    return hp, status, parts[-1] == "fnt"


class BattleState:
    def __init__(self) -> None:
        self.players: dict[str, int] = {}
        self.preview: tuple[list[str], list[str]] = ([], [])
        self.sides: tuple[Side, Side] | None = None
        self.weather: str | None = None
        self.terrain: str | None = None
        self.trick_room = False
        self.snapshots: list[Snapshot] = []
        self.winner: int | None = None
        self.decisions: list[Decision] = []
        self.pending: list[int | None] = [None, None]  # turn snapshot awaiting each side's choice
        self.tera_now = [False, False]                 # side terastallized this turn
        self.moved = False                             # any move used yet this turn
        self.encored = [False, False]                  # Encore replaces the chosen move
        self.last_switch: list[int | None] = [None, None]  # decision index of each side's latest switch

    # --- lookups ---------------------------------------------------------
    def _side_idx(self, ident: str) -> int:
        if ident.startswith("p1"):
            return 0
        if ident.startswith("p2"):
            return 1
        raise ParseError(f"bad ident {ident!r}")

    def _mon(self, ident: str) -> tuple[Side, Mon, int] | None:
        """Resolve 'p1a: Nick' (active) or 'p1: Nick' (benched)."""
        ident = ident.strip()
        if not ident or ident[:2] not in ("p1", "p2"):
            return None
        side = self.sides[self._side_idx(ident)]
        pos, _, nick = ident.partition(": ")
        if len(pos) == 3 and side.active is not None:  # 'p1a'
            return side, side.mons[side.active], side.active
        slot = side.nick.get(nick)
        if slot is None:
            return None
        return side, side.mons[slot], slot

    # --- events ----------------------------------------------------------
    def _switch(self, ident: str, details: str, hp_status: str) -> None:
        side = self.sides[self._side_idx(ident)]
        nick = ident.partition(": ")[2]
        species = _species_from_details(details)
        slot = _match_slot(side, species)
        if side.active is not None:
            side.mons[side.active].boosts = {}
        self.encored[self._side_idx(ident)] = False  # volatiles end on switching out
        side.active = slot
        side.nick[nick] = slot
        mon = side.mons[slot]
        mon.species = species
        mon.revealed = True
        mon.hp, mon.status, mon.fainted = _parse_hp(hp_status)

    def _reveal_from_tags(self, subject: str, tags: list[str]) -> None:
        """Credit '[from] item: X' / '[from] ability: X' to its owner."""
        src = next((t[7:].strip() for t in tags if t.startswith("[from]")), None)
        if not src:
            return
        of = next((t[5:].strip() for t in tags if t.startswith("[of]")), None)
        owner = self._mon(of or subject)
        if owner is None:
            return
        _, mon, _ = owner
        if src.startswith("item:"):
            _set_item(mon, to_id(src[5:]))
        elif src.startswith("ability:"):
            mon.ability = to_id(src[8:])

    def handle(self, parts: list[str]) -> None:
        cmd = parts[0]
        args = [p for p in parts[1:] if not p.startswith("[")]
        tags = [p for p in parts[1:] if p.startswith("[")]

        if cmd == "player" and len(args) >= 2 and args[1]:
            self.players[args[1]] = 0 if args[0] == "p1" else 1
        elif cmd == "poke":
            self.preview[self._side_idx(args[0])].append(_species_from_details(args[1]))
        elif cmd == "start":
            if any(len(p) != 6 for p in self.preview):
                raise ParseError(f"team sizes {[len(p) for p in self.preview]}")
            self.sides = tuple(Side([Mon(s) for s in p]) for p in self.preview)
        elif self.sides is None:
            return
        elif cmd == "switch":
            si = self._side_idx(args[0])
            side = self.sides[si]
            slot = _match_slot(side, _species_from_details(args[1]))
            if self.pending[si] is not None and not self.moved:  # chosen at the start of the turn
                self.decisions.append(Decision(self.pending[si], si, None, switch=slot))
                self.last_switch[si] = len(self.decisions) - 1
                self.pending[si] = None
            elif self.snapshots:  # mid/end-of-turn switch: snapshot the state it was chosen in
                self.pending[si] = None  # switched out (Eject Button...) before its own action
                self.snapshots.append(self._snapshot(self.snapshots[-1].turn, kind=1))
                self.decisions.append(Decision(len(self.snapshots) - 1, si, None, switch=slot))
                self.last_switch[si] = len(self.decisions) - 1
            else:
                self.last_switch[si] = None
            self._switch(args[0], args[1], args[2])
        elif cmd == "drag":  # forced out by Roar, Dragon Tail...: not a choice
            self.last_switch[self._side_idx(args[0])] = None
            self._switch(args[0], args[1], args[2])
        elif cmd == "replace":  # Illusion broken: the active mon is really someone else
            side = self.sides[self._side_idx(args[0])]
            old = side.mons[side.active]
            slot = _match_slot(side, _species_from_details(args[1]))
            si = self._side_idx(args[0])
            if self.last_switch[si] is not None:  # the switch that brought it in really chose this slot
                self.decisions[self.last_switch[si]].switch = slot
            new = side.mons[slot]
            new.hp, new.status, new.revealed, new.boosts = old.hp, old.status, True, old.boosts
            old.boosts = {}
            side.active = slot
            side.nick[args[0].partition(": ")[2]] = slot
        elif cmd == "turn":
            self.snapshots.append(self._snapshot(int(args[0])))
            self.pending = [len(self.snapshots) - 1] * 2
            self.tera_now = [False, False]
            self.moved = False
        elif cmd == "upkeep":  # end of turn: anything still pending is unknown
            self.pending = [None, None]
        elif cmd == "cant":
            if args and args[0][:2] in ("p1", "p2"):
                self.pending[self._side_idx(args[0])] = None
        elif cmd == "win":
            if args[0] not in self.players:
                raise ParseError(f"unknown winner {args[0]!r}")
            self.winner = self.players[args[0]]
        elif cmd == "tie":
            raise ParseError("tie")
        elif cmd == "move":
            si = self._side_idx(args[0])
            if self.pending[si] is not None:
                mv = to_id(args[1]) if len(args) > 1 else ""
                if not tags_from(tags) and not self.encored[si] and mv not in ("struggle", "recharge", ""):
                    self.decisions.append(Decision(self.pending[si], si, mv, tera=self.tera_now[si]))
                self.pending[si] = None
            self.moved = True
            r = self._mon(args[0])
            # Moves called by other moves (Sleep Talk, Copycat...) carry [from]
            if r and not tags and len(args) > 1:
                _, mon, _ = r
                mv = to_id(args[1])
                if mv != "struggle" and mv not in mon.moves and len(mon.moves) < MAX_MOVES:
                    mon.moves.append(mv)
        elif cmd in ("-damage", "-heal", "-sethp"):
            r = self._mon(args[0])
            if r and len(args) > 1:
                _, mon, _ = r
                mon.hp, status, fnt = _parse_hp(args[1])
                mon.status = status
                mon.fainted = mon.fainted or fnt
            self._reveal_from_tags(args[0], tags)
        elif cmd == "faint":
            if args and args[0][:2] in ("p1", "p2"):
                self.pending[self._side_idx(args[0])] = None  # fainted before choosing to act
            r = self._mon(args[0])
            if r:
                r[1].fainted, r[1].hp = True, 0.0
        elif cmd == "-status":
            r = self._mon(args[0])
            if r:
                r[1].status = args[1]
            self._reveal_from_tags(args[0], tags)
        elif cmd == "-curestatus":
            r = self._mon(args[0])
            if r:
                r[1].status = None
        elif cmd == "-cureteam":
            r = self._mon(args[0])
            if r:
                for m in r[0].mons:
                    m.status = None
        elif cmd in ("-boost", "-unboost"):
            r = self._mon(args[0])
            if r and len(args) > 2:
                sign = 1 if cmd == "-boost" else -1
                b = r[1].boosts
                b[args[1]] = max(-6, min(6, b.get(args[1], 0) + sign * int(args[2])))
            self._reveal_from_tags(args[0], tags)
        elif cmd == "-setboost":
            r = self._mon(args[0])
            if r and len(args) > 2:
                r[1].boosts[args[1]] = int(args[2])
        elif cmd in ("-clearboost", "-clearallboost"):
            if cmd == "-clearallboost":
                for s in self.sides:
                    if s.active is not None:
                        s.mons[s.active].boosts = {}
            else:
                r = self._mon(args[0])
                if r:
                    r[1].boosts = {}
        elif cmd == "-clearnegativeboost":
            r = self._mon(args[0])
            if r:
                r[1].boosts = {k: v for k, v in r[1].boosts.items() if v > 0}
        elif cmd == "-item":
            r = self._mon(args[0])
            if r:
                _set_item(r[1], to_id(args[1]))
        elif cmd == "-enditem":
            r = self._mon(args[0])
            if r:
                if r[1].first_item == UNK and len(args) > 1:  # e.g. a consumed berry
                    r[1].first_item = to_id(args[1])
                r[1].item = NONE
        elif cmd == "-ability":
            r = self._mon(args[0])
            if r and len(args) > 1:
                r[1].ability = to_id(args[1])
        elif cmd == "-activate":
            r = self._mon(args[0])
            if r and len(args) > 1:
                if args[1].startswith("ability:"):
                    r[1].ability = to_id(args[1][8:])
                elif args[1].startswith("item:"):
                    _set_item(r[1], to_id(args[1][5:]))
            self._reveal_from_tags(args[0], tags)
        elif cmd == "-terastallize":
            r = self._mon(args[0])
            if r:
                r[1].tera = to_id(args[1])
                r[0].tera_used = True
                self.tera_now[self._side_idx(args[0])] = True
        elif cmd == "-weather":
            w = to_id(args[0])
            w = WEATHER_ALIASES.get(w, w)
            self.weather = w if w in WEATHERS else None
            self._reveal_from_tags(args[0], tags)
        elif cmd in ("-fieldstart", "-fieldend"):
            f = to_id(args[0].replace("move:", ""))
            on = cmd == "-fieldstart"
            if f == "trickroom":
                self.trick_room = on
            elif f in TERRAINS:
                self.terrain = f if on else None
        elif cmd in ("-sidestart", "-sideend"):
            side = self.sides[self._side_idx(args[0])]
            c = to_id(args[1].replace("move:", ""))
            if c in SIDE_CONDS:
                if cmd == "-sidestart":
                    side.conds[c] = min(side.conds.get(c, 0) + 1, SIDE_COND_MAX.get(c, 1))
                else:
                    side.conds.pop(c, None)
        elif cmd == "-swapsideconditions":  # Court Change
            a, b = self.sides
            a.conds, b.conds = b.conds, a.conds
        elif cmd in ("-supereffective", "-resisted", "-immune", "-fail", "-start", "-end", "-crit"):
            if cmd in ("-start", "-end") and len(args) > 1 and args[0][:2] in ("p1", "p2") \
                    and to_id(args[1].replace("move:", "")) == "encore":
                self.encored[self._side_idx(args[0])] = cmd == "-start"
            if args:
                self._reveal_from_tags(args[0], tags)

    def _snapshot(self, turn: int, kind: int = 0) -> Snapshot:
        def mon_dict(m: Mon, active: bool) -> dict:
            return {
                "species": to_id(m.species),
                "hp": m.hp,
                "status": m.status,
                "fainted": m.fainted,
                "active": active,
                "revealed": m.revealed,
                "item": m.item,
                "ability": m.ability,
                "tera": m.tera,
                "moves": list(m.moves),
                "boosts": dict(m.boosts) if active else {},
            }

        return Snapshot(
            turn=turn,
            sides=tuple([mon_dict(m, i == s.active) for i, m in enumerate(s.mons)] for s in self.sides),
            side_conds=tuple(dict(s.conds) for s in self.sides),
            tera_used=tuple(s.tera_used for s in self.sides),
            weather=self.weather,
            terrain=self.terrain,
            trick_room=self.trick_room,
            kind=kind,
        )

    def hindsight(self) -> tuple[list[dict], list[dict]]:
        """Per side, what it revealed about each of its own Pokémon by the end of the battle."""
        return tuple([{"item": m.first_item, "ability": m.ability, "moves": list(m.moves)} for m in s.mons]
                     for s in self.sides)


def parse_log(log: str) -> ParsedBattle:
    st = BattleState()
    for line in log.split("\n"):
        if not line.startswith("|") or len(line) < 2:
            continue
        parts = line[1:].split("|")
        try:
            st.handle(parts)
        except (IndexError, ValueError) as e:
            raise ParseError(f"{e!r} on line {line!r}") from e
    if st.winner is None:
        raise ParseError("no winner")
    if not st.snapshots:
        raise ParseError("no turns")
    return ParsedBattle(st.snapshots, st.winner, st.decisions, st.hindsight())
