"""The one Arena this process runs, built on first use (loading the checkpoint takes a moment)."""

from __future__ import annotations

import threading

from django.conf import settings

from .arena import FORMAT, Arena, server_config
from .teams import catalog

_arena: Arena | None = None
_lock = threading.Lock()


def build_arena() -> Arena:
    from pokeml.bot import PolicyPlayer
    from pokeml.policy import load_policy

    model, vocab = load_policy(settings.POKEML_CHECKPOINT, "cpu")
    server = server_config(settings.SHOWDOWN_SERVER)

    def make_bot(account, team):
        return PolicyPlayer(model=model, vocab=vocab, device="cpu", delay=settings.BOT_DELAY,
                            account_configuration=account, battle_format=FORMAT, server_configuration=server,
                            team=team, max_concurrent_battles=1)

    return Arena(make_bot, [t["packed"] for t in catalog()], server, max_battles=settings.MAX_BATTLES,
                 idle_seconds=settings.BATTLE_IDLE_MINUTES * 60)


def get_arena() -> Arena:
    global _arena
    with _lock:
        if _arena is None:
            _arena = build_arena()
        return _arena


def set_arena(arena: Arena | None) -> None:
    """Swap in another arena (tests)."""
    global _arena
    with _lock:
        _arena = arena
