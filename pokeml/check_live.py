"""Play random-bot Gen 9 OU games on a local Showdown server and check live features.

    uv run python -m pokeml.check_live --games 250
    uv run python -m pokeml.check_live --games 250 --name w2   # run several at once with different names

Needs a Showdown server on localhost:8000 (see README) and the team pools
(`uv run python -m pokeml.teams`). For every decision a bot makes it checks:
  1. the live state equals parsing that bot's full battle log afterwards
     (the incremental view matches the offline one used for training data);
  2. what each bot sees of its opponent equals the opponent's own view of
     that side, apart from HP, which owners see exactly and opponents see in percent;
  3. features() produces arrays of the training shapes, with the bot's side first.
Exits with code 1 if any game fails or any check doesn't hold.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from collections import Counter
from pathlib import Path

from poke_env import AccountConfiguration, LocalhostServerConfiguration
from poke_env.player import RandomPlayer

from .features import CATEGORIES, N_FIELDF, N_INT, N_MONF, N_SIDEF, SPECIAL
from .live import LivePlayer, private_team
from .parse import ParseError, parse_log
from .teams import TeamPool

HP_TOL = 0.011  # opponents see HP rounded to whole percents


class RandomLivePlayer(LivePlayer, RandomPlayer):
    """Random moves, but records the live snapshot at every decision."""

    def __init__(self, *args, vocab, **kwargs) -> None:
        super().__init__(*args, keep_finished=True, **kwargs)
        self.vocab = vocab
        self.decisions: dict[str, list[tuple[int, bool, object]]] = {}
        self.problems: Counter[str] = Counter()

    def choose_move(self, battle):
        forced = any(battle.force_switch) if isinstance(battle.force_switch, list) else bool(battle.force_switch)
        try:
            snap = self.snapshot(battle)
            x = self.features(battle, self.vocab)
            if (x["ints"].shape != (1, 2, 6, N_INT) or x["mon_f"].shape != (1, 2, 6, N_MONF)
                    or x["side_f"].shape != (1, 2, N_SIDEF) or x["field_f"].shape != (1, N_FIELDF)):
                self.problems["feature shapes"] += 1
            if len(private_team(battle)) != 6:
                self.problems["private team size"] += 1
            # side 0 of the features is the bot: its own HP is exact, not a whole percent
            me = self.me(battle)
            if abs(x["mon_f"][0, 0, :, 0] - [m["hp"] for m in snap.sides[me]]).max() > 1e-6:
                self.problems["features not flipped to the bot's side"] += 1
            self.decisions.setdefault(battle.battle_tag, []).append((battle.turn, forced, snap))
        except ParseError as e:
            self.problems[f"live parse: {str(e)[:50]}"] += 1
        return super().choose_move(battle)


def _side_diff(a: list[dict], b: list[dict]) -> list[str]:
    """Fields where two views of one side's six Pokémon disagree (HP with tolerance)."""
    out = []
    for ma, mb in zip(a, b):
        for k in ma:
            if k == "hp":
                if abs(ma[k] - mb[k]) > HP_TOL:
                    out.append("hp")
            elif ma[k] != mb[k]:
                out.append(k)
    return out


def check(p1: RandomLivePlayer, p2: RandomLivePlayer) -> tuple[Counter[str], Counter[str]]:
    """Returns (problems, how many comparisons of each kind ran)."""
    problems = p1.problems + p2.problems
    ran: Counter[str] = Counter()
    for tag in set(p1.live) | set(p2.live):
        views = {}
        for pl in (p1, p2):
            lb = pl.live.get(tag)
            if lb is None:
                problems["missing battle log"] += 1
                continue
            if lb.error:
                problems[f"live parse: {lb.error[:50]}"] += 1
                continue
            try:
                parsed = parse_log("\n".join(lb.log))
            except ParseError as e:
                problems[f"offline parse: {str(e)[:50]}"] += 1
                continue
            by_turn = {s.turn: s for s in parsed.snapshots}
            role = 0 if pl.battles[tag].player_role == "p1" else 1
            for turn, forced, snap in pl.decisions.get(tag, []):
                if not forced:
                    ran["live vs offline"] += 1
                    if by_turn.get(turn) != snap:
                        problems["live != offline parse"] += 1
                    views[(role, turn)] = snap
        for (role, turn), snap in views.items():
            other = views.get((1 - role, turn))
            if other is None:
                continue
            ran["view vs view"] += 1
            opp = 1 - role  # compare my view of the opponent's side with their own view of it
            for k in _side_diff(snap.sides[opp], other.sides[opp]):
                problems[f"views disagree on {k}"] += 1
    return problems, ran


async def run(n_games: int, name: str, vocab, concurrency: int) -> int:
    kw = dict(battle_format="gen9ou", server_configuration=LocalhostServerConfiguration,
              max_concurrent_battles=concurrency, vocab=vocab)
    p1 = RandomLivePlayer(AccountConfiguration(f"live{name}a", None), team=TeamPool("train"), **kw)
    p2 = RandomLivePlayer(AccountConfiguration(f"live{name}b", None), team=TeamPool("train"), **kw)
    t = time.time()
    await p1.battle_against(p2, n_battles=n_games)
    dt = time.time() - t
    finished = sum(b.finished for b in p1.battles.values())
    decisions = sum(len(v) for v in p1.decisions.values()) + sum(len(v) for v in p2.decisions.values())
    problems, ran = check(p1, p2)
    if not ran["live vs offline"] or not ran["view vs view"]:
        problems["no comparisons ran"] += 1
    if finished != n_games:
        problems["unfinished games"] += n_games - finished
    print(f"[{name}] {finished}/{n_games} games in {dt:.0f}s ({finished / dt:.1f}/s), "
          f"{decisions} decisions, {dict(ran)}, p1 won {p1.n_won_battles}")
    for k, v in problems.most_common():
        print(f"[{name}]   {v:6d}  {k}")
    print(f"[{name}] {'OK' if not problems else 'FAILED'}")
    return 1 if problems else 0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--games", type=int, default=100)
    ap.add_argument("--name", default="w1", help="suffix for the bots' usernames; unique per process")
    ap.add_argument("--concurrency", type=int, default=16)
    ap.add_argument("--vocab", type=Path, default=Path("checkpoints/winpred/vocab.json"))
    args = ap.parse_args()
    if args.vocab.exists():
        vocab = json.loads(args.vocab.read_text())
    else:  # no trained model here: everything maps to UNK, which still exercises the code
        vocab = {c: list(SPECIAL) for c in CATEGORIES}
    sys.exit(asyncio.run(run(args.games, args.name, vocab, args.concurrency)))


if __name__ == "__main__":
    main()
