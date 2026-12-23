"""Play a trained policy against poke-env's baseline bots on a local Showdown server.

    uv run python -m pokeml.evaluate --policy checkpoints/policy --games 200
    uv run python -m pokeml.evaluate --policy checkpoints/policy --opponents random maxpower heuristic
    uv run python -m pokeml.evaluate --opponents heuristic --games 3 --concurrency 1 --delay 2   # to watch
    uv run python -m pokeml.evaluate --policy checkpoints/rl --baseline checkpoints/policy --games 1000  # step 3

Both sides draw from the held-out test teams. Prints each win rate with a 95%
interval. Step 2 targets: at least 95% against random, above 50% against maxpower.
"""

from __future__ import annotations

import argparse
import asyncio
import math
import time

from poke_env import AccountConfiguration
from poke_env.player import MaxBasePowerPlayer, RandomPlayer, SimpleHeuristicsPlayer

from .bot import PolicyPlayer
from .teams import TeamPool

OPPONENTS = {"random": RandomPlayer, "maxpower": MaxBasePowerPlayer, "heuristic": SimpleHeuristicsPlayer}


def interval(wins: int, n: int) -> tuple[float, float]:
    """Wilson 95% interval for a win rate."""
    if n == 0:
        return 0.0, 1.0
    z, p = 1.96, wins / n
    c = (p + z * z / (2 * n)) / (1 + z * z / n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return c - h, c + h


async def run(args) -> None:
    common = dict(battle_format="gen9ou", max_concurrent_battles=args.concurrency)
    bot = PolicyPlayer.from_checkpoint(args.policy, device=args.device, temperature=args.temperature, delay=args.delay,
                                       account_configuration=AccountConfiguration(f"policy{args.name}", None),
                                       team=TeamPool(args.teams, seed=0), **common)
    names = list(args.opponents) + (["baseline"] if args.baseline else [])
    for name in names:
        acc = AccountConfiguration(f"{name[:8]}{args.name}", None)
        if name == "baseline":  # another trained policy, e.g. the step 2 bot, also greedy
            opp = PolicyPlayer.from_checkpoint(args.baseline, device=args.device, account_configuration=acc,
                                               team=TeamPool(args.teams, seed=1), **common)
        else:
            opp = OPPONENTS[name](account_configuration=acc, team=TeamPool(args.teams, seed=1), **common)
        before_w, before_n, t = bot.n_won_battles, bot.n_finished_battles, time.time()
        await bot.battle_against(opp, n_battles=args.games)
        w, n = bot.n_won_battles - before_w, bot.n_finished_battles - before_n
        lo, hi = interval(w, n)
        print(f"vs {name:9s} won {w}/{n} = {w / max(n, 1):.1%} (95% {lo:.1%}-{hi:.1%}) "
              f"in {time.time() - t:.0f}s", flush=True)
    print(f"decisions made without the model: {bot.fallbacks}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--policy", default="checkpoints/policy")
    ap.add_argument("--opponents", nargs="*", default=list(OPPONENTS), choices=list(OPPONENTS))
    ap.add_argument("--baseline", default=None, help="also play this policy folder (e.g. checkpoints/policy)")
    ap.add_argument("--games", type=int, default=200)
    ap.add_argument("--teams", default="test", choices=["train", "test"])
    ap.add_argument("--temperature", type=float, default=0.0, help="0 = always the top action")
    ap.add_argument("--delay", type=float, default=0.0,
                    help="seconds the policy waits before each move, to watch games in the browser (try 2)")
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--concurrency", type=int, default=16)
    ap.add_argument("--name", default="e1", help="suffix for usernames; unique per process")
    asyncio.run(run(ap.parse_args()))


if __name__ == "__main__":
    main()
