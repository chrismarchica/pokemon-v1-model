"""Battles between website visitors and the bot on the local Showdown server.

Each match is two Showdown connections: the bot (any poke-env Player, normally
pokeml.bot.PolicyPlayer) and a HumanPlayer that waits for the visitor's choice
from the API. The bot is a separate Showdown user, so it only ever sees what the
server shows an opponent; the visitor's hidden information stays hidden.

poke-env runs every connection on its background loop (POKE_LOOP). Battle
objects are only read or changed on that loop: Django threads go through
Arena._call, so a page never sees a half-updated battle.

poke-env handles one battle's messages one at a time, under a lock. So the
HumanPlayer never waits for the visitor inside that handler: it notes the
open decision and returns at once, and Arena.act sends the visitor's choice
to Showdown itself. (Waiting there would hold the lock, and messages such as
a forfeit or the opponent's moves would queue up behind the visitor.)

This module does not import Django, so it can be used and tested on its own.
"""

from __future__ import annotations

import asyncio
import json
import random
import secrets
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import dataclass, field
from pathlib import Path

from poke_env import AccountConfiguration, ServerConfiguration
from poke_env.battle import AbstractBattle, Move, Pokemon
from poke_env.concurrency import POKE_LOOP
from poke_env.player import Player

from . import dex

FORMAT = "gen9ou"


class NotFound(KeyError):
    """No battle with that id (it never existed or was cleaned up)."""


class ChoiceError(ValueError):
    """The submitted action isn't allowed right now."""


class StaleChoice(ChoiceError):
    """The action answers a decision the server is no longer waiting for."""


class Busy(RuntimeError):
    """Too many battles are running."""


class _Later:
    """An order with no message: poke-env sends nothing, and the visitor's choice is sent later."""
    message = ""


def server_config(address: str) -> ServerConfiguration:
    """ServerConfiguration for a Showdown server at host:port (or a full ws:// URL)."""
    url = address if "://" in address else f"ws://{address}/showdown/websocket"
    return ServerConfiguration(url, "https://play.pokemonshowdown.com/action.php?")


class HumanPlayer(Player):
    """A Showdown player whose choices come from the API instead of code.

    When Showdown asks for a decision, teampreview/choose_move record it in
    self.pending and send nothing; Arena.act sends the visitor's choice.
    """

    DEFAULT_CHOICE_CHANCE = 0.0  # after an invalid choice, ask the visitor again instead of playing a default

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.log: list[str] = []  # the battle's protocol lines, as this player sees them
        self.pending: tuple[int, str] | None = None  # (decision number, "teampreview" or "move")
        self.decisions = 0

    async def _handle_battle_message(self, split_messages: list[list[str]]) -> None:
        for parts in split_messages[1:]:
            if len(parts) > 1 and parts[1] in ("request", ""):
                continue  # requests hold our own team as JSON; the state endpoint covers them
            if parts:
                self.log.append("|".join(parts))
        await super()._handle_battle_message(split_messages)

    def teampreview(self, battle: AbstractBattle) -> str:
        self._ask("teampreview")
        return ""

    def choose_move(self, battle: AbstractBattle):
        self._ask("move")
        return _Later()

    def _ask(self, kind: str) -> None:
        self.decisions += 1
        self.pending = (self.decisions, kind)


@dataclass
class Match:
    id: str
    human: HumanPlayer
    bot: Player
    created: float = field(default_factory=time.time)
    touched: float = field(default_factory=time.time)  # last time the visitor asked about it
    task: Future | None = None  # bot.battle_against(human), running on POKE_LOOP

    @property
    def battle(self) -> AbstractBattle | None:
        return next(iter(self.human.battles.values()), None)


class Arena:
    """Starts, tracks and cleans up visitor-vs-bot battles.

    make_bot(account, packed_team) builds the bot's Player for one battle; bot_teams
    is the pool its team is drawn from. Matches live in memory, so run one process.
    """

    def __init__(self, make_bot: Callable[[AccountConfiguration, str], Player], bot_teams: list[str],
                 server: ServerConfiguration, max_battles: int = 20, idle_seconds: float = 1800,
                 keep_finished_seconds: float = 600, start_timeout: float = 30) -> None:
        if not bot_teams:
            raise ValueError("the bot needs at least one team")
        self.make_bot, self.bot_teams, self.server = make_bot, bot_teams, server
        self.max_battles, self.idle_seconds = max_battles, idle_seconds
        self.keep_finished_seconds, self.start_timeout = keep_finished_seconds, start_timeout
        self.matches: dict[str, Match] = {}
        self.lock = threading.Lock()

    # --- called from Django threads -------------------------------------------------

    def start(self, team: str) -> str:
        """Start a battle with the visitor playing `team` (packed or export format); returns its id."""
        self.reap()
        with self.lock:
            if len(self.matches) >= self.max_battles:
                raise Busy(f"{self.max_battles} battles are already running; try again in a few minutes")
            tag = secrets.token_hex(4)  # Showdown names: at most 18 characters
            human = HumanPlayer(account_configuration=AccountConfiguration(f"you{tag}", None),
                                battle_format=FORMAT, server_configuration=self.server, team=team,
                                max_concurrent_battles=1)
            bot = self.make_bot(AccountConfiguration(f"bot{tag}", None), random.choice(self.bot_teams))
            match = Match(secrets.token_urlsafe(9), human, bot)
            self.matches[match.id] = match
        match.task = asyncio.run_coroutine_threadsafe(bot.battle_against(human, n_battles=1), POKE_LOOP)
        return match.id

    def state(self, match_id: str, since: int = 0) -> dict:
        """What the visitor can see now, with the log lines from index `since` on."""
        match = self._get(match_id)
        return self._call(self._run(describe, match, since, self.start_timeout))

    def act(self, match_id: str, decision: int, choice: dict) -> None:
        """Answer decision number `decision` with {"lead": id}, {"move": id, "tera": bool} or {"switch": id}."""
        match = self._get(match_id)
        self._call(resolve(match, decision, choice))

    def forfeit(self, match_id: str) -> None:
        match = self._get(match_id)
        self._call(self._forfeit(match))

    def reap(self) -> None:
        """Close finished battles after a while, and forfeit ones the visitor abandoned."""
        self._call(self._reap(), timeout=30)

    def count(self) -> int:
        with self.lock:
            return len(self.matches)

    def close_all(self) -> None:
        with self.lock:
            matches = list(self.matches.values())
        for m in matches:
            self._call(self._close(m), timeout=30)

    # --- internals ------------------------------------------------------------------

    def _get(self, match_id: str) -> Match:
        with self.lock:
            match = self.matches.get(match_id)
        if match is None:
            raise NotFound(match_id)
        match.touched = time.time()
        return match

    @staticmethod
    def _call(coro, timeout: float = 10):
        return asyncio.run_coroutine_threadsafe(coro, POKE_LOOP).result(timeout)

    @staticmethod
    async def _run(fn, *args):
        return fn(*args)

    async def _forfeit(self, match: Match) -> None:
        battle = match.battle
        if battle is not None and not battle.finished:
            await match.human.ps_client.send_message("/forfeit", battle.battle_tag)

    async def _reap(self) -> None:
        now = time.time()
        with self.lock:
            matches = list(self.matches.values())
        for m in matches:
            battle = m.battle
            idle = now - m.touched
            if battle is None:
                if now - m.created > max(self.start_timeout, 60) and idle > 60:
                    await self._close(m)  # never started and nobody is looking
            elif battle.finished:
                if idle > self.keep_finished_seconds:
                    await self._close(m)
            elif idle > self.idle_seconds:
                await self._close(m)

    async def _close(self, match: Match) -> None:
        with self.lock:
            self.matches.pop(match.id, None)
        try:
            await self._forfeit(match)
        except Exception:
            pass
        match.human.pending = None
        for player in (match.human, match.bot):
            try:
                await player.ps_client.stop_listening()
            except Exception:  # never connected, or already closed
                pass
        if match.task is not None and not match.task.done():
            match.task.cancel()


# --- reading and answering a battle (run on POKE_LOOP) ----------------------------------

def _name(e) -> str | None:
    return e.name.lower() if e is not None else None


NAMES = json.loads((Path(__file__).parent / "names.json").read_text())  # scripts/export_names.js
WEATHER = {"raindance": "Rain", "sunnyday": "Sun", "sandstorm": "Sandstorm", "snow": "Snow",
           "snowscape": "Snow", "desolateland": "Harsh sun", "primordialsea": "Heavy rain",
           "deltastream": "Strong winds"}


def _species(mon: Pokemon) -> dict:
    return {"species": mon.species, "name": dex.display_name(mon.species), "sprite": dex.sprite(mon.species),
            "types": dex.types(mon.species)}


def _item(item: str | None) -> str | None:
    return NAMES["items"].get(item, item) if item else None


def _ability(ability: str | None) -> str | None:
    return NAMES["abilities"].get(ability, ability) if ability else None


def _title(e) -> str:
    """SideCondition.STEALTH_ROCK -> "Stealth Rock" """
    return e.name.replace("_", " ").title()


def _move(mv: Move) -> dict:
    return {"id": mv.id, "name": mv.entry.get("name", mv.id), "type": _name(mv.type), "category": _name(mv.category), "base_power": mv.base_power,
            "accuracy": mv.accuracy, "pp": mv.current_pp, "max_pp": mv.max_pp}


def _seen_move(mv: Move) -> dict:
    return {"id": mv.id, "name": mv.entry.get("name", mv.id), "type": _name(mv.type), "category": _name(mv.category)}


def _own(key: str, mon: Pokemon) -> dict:
    return {"id": key, **_species(mon), "level": mon.level, "hp": mon.current_hp, "max_hp": mon.max_hp,
            "hp_fraction": round(mon.current_hp_fraction, 3), "status": _name(mon.status), "active": mon.active,
            "fainted": mon.fainted, "item": _item(mon.item), "ability": _ability(mon.ability),
            "tera_type": _name(mon.tera_type), "terastallized": mon.is_terastallized,
            "boosts": {k: v for k, v in mon.boosts.items() if v}, "stats": dict(mon.stats or {}),
            "moves": [_move(mv) for mv in mon.moves.values()]}


def _theirs(mon: Pokemon) -> dict:
    """Only what the visitor has been shown about an opposing Pokémon."""
    item = mon.item
    hp = round(mon.current_hp_fraction, 3) if mon.max_hp else 1.0  # team preview: HP not shown yet
    return {**_species(mon), "level": mon.level, "hp_fraction": hp,
            "status": _name(mon.status), "active": mon.active, "fainted": mon.fainted,
            "item": None if item == "unknown_item" else (_item(item) or "none"), "ability": _ability(mon.ability),
            "tera_type": _name(mon.tera_type) if mon.is_terastallized else None,
            "terastallized": mon.is_terastallized, "boosts": {k: v for k, v in mon.boosts.items() if v},
            "moves": [_seen_move(mv) for mv in mon.moves.values()]}


def _failure(match: Match, start_timeout: float) -> str | None:
    """Why a battle that hasn't started never will, if it is already clear."""
    for player in (match.human, match.bot):
        conn = getattr(player.ps_client, "_listening_coroutine", None)
        if conn is not None and conn.done() and conn.exception() is not None:
            return f"can't reach the Showdown server: {conn.exception()!r}"
    if match.task is not None and match.task.done() and match.task.exception() is not None:
        return f"battle failed to start: {match.task.exception()!r}"
    if time.time() - match.created > start_timeout:
        return "battle didn't start in time (is the Showdown server running?)"
    return None


def describe(match: Match, since: int, start_timeout: float) -> dict:
    human, battle = match.human, match.battle
    since = max(0, since)
    out = {"id": match.id, "status": "starting", "decision": None, "kind": None, "turn": 0, "result": None,
           "error": None, "team": [], "opponent": [],
           "field": {"weather": [], "terrain": [], "your_side": {}, "their_side": {}}, "options": None,
           "log": human.log[since:], "log_next": len(human.log)}
    if battle is None:
        error = _failure(match, start_timeout)
        if error:
            out.update(status="error", error=error)
        return out

    out["turn"] = battle.turn
    out["team"] = [_own(key, mon) for key, mon in battle.team.items()]
    seen = battle.opponent_team.values() if battle.opponent_team else battle.teampreview_opponent_team
    out["opponent"] = [_theirs(mon) for mon in seen]
    out["field"] = {"weather": [WEATHER.get(_name(w), _title(w)) for w in battle.weather],
                    "terrain": [_title(f) for f in battle.fields],
                    "your_side": {_title(c): n for c, n in battle.side_conditions.items()},
                    "their_side": {_title(c): n for c, n in battle.opponent_side_conditions.items()}}

    if battle.finished:
        out["status"] = "finished"
        out["result"] = "won" if battle.won else "lost" if battle.lost else "tie"
    elif human.pending is not None:
        number, kind = human.pending
        out.update(status="your_turn", decision=number, kind=kind)
        if kind == "move":
            switches = {id(m) for m in battle.available_switches}
            out["options"] = {"moves": [_move(mv) for mv in battle.available_moves],
                              "switches": [k for k, m in battle.team.items() if id(m) in switches],
                              "can_tera": bool(battle.can_tera), "force_switch": bool(battle.force_switch),
                              "trapped": bool(battle.trapped)}
        else:
            out["options"] = {"leads": list(battle.team)}
    else:
        out["status"] = "waiting"  # the bot or the server is busy
    return out


async def resolve(match: Match, decision: int, choice: dict) -> None:
    """Check the visitor's choice against the open decision and send it to Showdown."""
    human, battle = match.human, match.battle
    if human.pending is None or human.pending[0] != decision or battle is None or battle.finished:
        raise StaleChoice("the battle isn't waiting for that decision; fetch the state again")
    message = choose(battle, human.pending[1], choice)
    human.pending = None  # before the await, so a second submit of the same decision is refused
    await human.ps_client.send_message(message, battle.battle_tag)


def choose(battle: AbstractBattle, kind: str, choice: dict) -> str:
    """The Showdown command for a choice, or ChoiceError if it isn't legal now."""

    if kind == "teampreview":
        keys = list(battle.team)
        lead = choice.get("lead")
        if lead not in keys:
            raise ChoiceError(f"lead must be one of {keys}")
        first = keys.index(lead)
        order = [first] + [i for i in range(len(keys)) if i != first]
        for mon in battle.team.values():
            mon._selected_in_teampreview = True  # poke-env asks overrides of teampreview to mark these
        return "/team " + "".join(str(i + 1) for i in order)

    if choice.get("move") is not None:
        move = {mv.id: mv for mv in battle.available_moves}.get(choice["move"])
        if move is None:
            raise ChoiceError(f"move must be one of {[mv.id for mv in battle.available_moves]}")
        tera = bool(choice.get("tera"))
        if tera and not battle.can_tera:
            raise ChoiceError("you can't Terastallize now")
        return Player.create_order(move, terastallize=tera).message
    elif choice.get("switch") is not None:
        mon = battle.team.get(choice["switch"])
        if mon is None or not any(mon is m for m in battle.available_switches):
            options = [k for k, m in battle.team.items() if any(m is s for s in battle.available_switches)]
            raise ChoiceError(f"switch must be one of {options}")
        return Player.create_order(mon).message
    raise ChoiceError("send a move or a switch")
