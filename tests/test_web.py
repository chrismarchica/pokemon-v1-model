"""Website API: request handling with a stand-in arena, and a full game on a live Showdown server.

The live test runs only when a Showdown server answers on localhost:8000
(`node pokemon-showdown start --no-security 8000`); otherwise it is skipped.
"""

import os
import socket
import sys
import time
from pathlib import Path

import pytest

pytest.importorskip("django")
pytest.importorskip("rest_framework")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "web" / "api"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402

settings.ALLOWED_HOSTS.append("testserver")  # Django's own test runner would add this

from rest_framework.test import APIClient  # noqa: E402

from battles import services  # noqa: E402
from battles.arena import Arena, ChoiceError, NotFound, StaleChoice, server_config  # noqa: E402
from battles import dex  # noqa: E402
from battles.teams import species  # noqa: E402

PACKED = ("Weavile||HeavyDutyBoots|Pressure|IcicleCrash|Jolly|,252,,,4,252|F||||,,,,,Fire]"
          "Bob|Dragonite|HeavyDutyBoots|Multiscale|ExtremeSpeed|Adamant|||||||")


class StubArena:
    def __init__(self):
        self.started, self.acted = [], []

    def start(self, team):
        self.started.append(team)
        return "m1"

    def state(self, match_id, since=0):
        if match_id != "m1":
            raise NotFound(match_id)
        return {"id": match_id, "status": "your_turn", "decision": 2, "since": since}

    def act(self, match_id, decision, choice):
        self.state(match_id)
        if decision != 2:
            raise StaleChoice("old decision")
        if choice.get("move") == "splash":
            raise ChoiceError("not available")
        self.acted.append((decision, choice))

    def forfeit(self, match_id):
        self.state(match_id)

    def count(self):
        return 1


@pytest.fixture
def stub():
    arena = StubArena()
    services.set_arena(arena)
    yield arena
    services.set_arena(None)


def test_species_from_packed_team():
    assert species(PACKED) == ["weavile", "dragonite"]
    assert species("|WeezingGalar|BlackSludge|Levitate|Toxic|Bold|||||||") == ["weezinggalar"]


def test_dex_names_types_and_sprites():
    assert dex.display_name("weezinggalar") == "Weezing-Galar"
    assert dex.types("Great Tusk") == ["ground", "fighting"]
    # Showdown's sprite file names: base species, then "-forme"; hyphens inside a base name go
    assert dex.sprite("weezinggalar") == "weezing-galar"
    assert dex.sprite("urshifurapidstrike") == "urshifu-rapidstrike"
    assert dex.sprite("greattusk") == "greattusk"
    assert dex.sprite("chiyu") == "chiyu"
    assert dex.sprite("hooh") == "hooh"


def test_battle_requests(stub):
    c = APIClient()
    assert c.post("/api/battles", {}, format="json").status_code == 400
    assert c.post("/api/battles", {"team_id": 0, "team": "x"}, format="json").status_code == 400
    assert c.get("/api/battles/nope").status_code == 404
    assert c.get("/api/battles/m1?since=5").json()["since"] == 5

    act = lambda body: c.post("/api/battles/m1/action", body, format="json")  # noqa: E731
    assert act({"decision": 2}).status_code == 400                      # no choice
    assert act({"decision": 2, "move": "x", "switch": "y"}).status_code == 400
    assert act({"decision": 2, "switch": "p1: Bob", "tera": True}).status_code == 400
    assert act({"decision": 1, "move": "earthquake"}).status_code == 409  # stale
    assert act({"decision": 2, "move": "splash"}).status_code == 400
    assert act({"decision": 2, "move": "earthquake", "tera": True}).status_code == 200
    assert stub.acted == [(2, {"move": "earthquake", "tera": True})]
    assert c.post("/api/battles/m1/forfeit").status_code == 200
    assert c.get("/api/health").json()["battles"] == 1


def test_ready_made_team(stub):
    if not settings.POKEML_TEAMS.exists():
        pytest.skip("no team pool (run `uv run python -m pokeml.teams`)")
    c = APIClient()
    teams = c.get("/api/teams?limit=3").json()
    assert len(teams["results"]) == 3 and len(teams["results"][0]["species"]) == 6
    assert len(teams["results"][0]["sprites"]) == 6
    assert c.post("/api/battles", {"team_id": teams["count"]}, format="json").status_code == 400
    assert c.post("/api/battles", {"team_id": 1}, format="json").status_code == 201
    assert stub.started and "]" in stub.started[0]


LEGAL_SET = """Great Tusk @ Booster Energy
Ability: Protosynthesis
Tera Type: Steel
EVs: 252 Atk / 4 SpD / 252 Spe
Jolly Nature
- Headlong Rush
- Ice Spinner
- Knock Off
- Rapid Spin
"""
OTHER_FIVE = """
Kingambit @ Leftovers
Ability: Supreme Overlord
Tera Type: Dark
EVs: 252 HP / 252 Atk / 4 SpD
Adamant Nature
- Swords Dance
- Kowtow Cleave
- Iron Head
- Sucker Punch

Gholdengo @ Choice Scarf
Ability: Good as Gold
Tera Type: Steel
EVs: 252 SpA / 4 SpD / 252 Spe
Timid Nature
- Make It Rain
- Shadow Ball
- Trick
- Focus Blast

Dragapult @ Choice Specs
Ability: Infiltrator
Tera Type: Ghost
EVs: 252 SpA / 4 SpD / 252 Spe
Timid Nature
- Draco Meteor
- Shadow Ball
- Flamethrower
- U-turn

Corviknight @ Leftovers
Ability: Pressure
Tera Type: Dragon
EVs: 252 HP / 168 Def / 88 SpD
Impish Nature
- Brave Bird
- Defog
- Roost
- U-turn

Clefable @ Leftovers
Ability: Magic Guard
Tera Type: Water
EVs: 252 HP / 252 Def / 4 SpD
Bold Nature
- Moonblast
- Moonlight
- Calm Mind
- Flamethrower
"""


def test_team_builder_data():
    if not (settings.SHOWDOWN_DIR / "dist" / "sim").exists():
        pytest.skip("no built Showdown checkout (set SHOWDOWN_DIR)")
    c = APIClient()
    dex = c.get("/api/dex").json()
    names = {sp["name"]: sp for sp in dex["species"]}
    assert "Great Tusk" in names and "Koraidon" not in names           # Ubers aren't offered
    assert names["Ogerpon-Wellspring"]["item"] == "wellspringmask"
    assert "protosynthesis" in names["Great Tusk"]["abilities"]
    assert "moody" not in dex["abilities"]                              # banned in OU
    assert len(dex["natures"]) == 25 and any(i["id"] == "leftovers" for i in dex["items"])
    moves = {m["id"]: m for m in c.get("/api/dex/greattusk").json()["moves"]}
    assert moves["headlongrush"]["type"] == "ground" and "batonpass" not in moves
    assert c.get("/api/dex/koraidon").status_code == 404

    check = lambda team: c.post("/api/teams/check", {"team": team}, format="json")  # noqa: E731
    assert check(LEGAL_SET + OTHER_FIVE).json() == {"ok": True}
    bad = check(LEGAL_SET.replace("Rapid Spin", "Spore") + OTHER_FIVE)
    assert bad.status_code == 400 and any("Spore" in e for e in bad.json()["errors"])


def test_schema_is_up_to_date():
    """web/api/openapi.json (and the page's types built from it) must match the views."""
    import json

    from drf_spectacular.generators import SchemaGenerator
    from drf_spectacular.renderers import OpenApiJsonRenderer

    schema = SchemaGenerator().get_schema(request=None, public=True)
    fresh = json.loads(OpenApiJsonRenderer().render(schema, renderer_context={}))
    committed = json.loads((ROOT / "web" / "api" / "openapi.json").read_text())
    assert fresh == committed, ("API changed: run `uv run python web/api/manage.py spectacular --format openapi-json "
                                "--file web/api/openapi.json` and `npm run types` in web/frontend")


def test_frontend_routes(tmp_path):
    """Non-API paths get the single-page app's 200.html; /api paths never do."""
    from django.test import override_settings

    c = APIClient()
    with override_settings(FRONTEND_BUILD=tmp_path):
        assert c.get("/battle/abc").status_code == 404  # not built yet
        (tmp_path / "200.html").write_text("<!doctype html><title>app</title>")
        for path in ("/", "/battle/abc"):
            r = c.get(path)
            assert r.status_code == 200 and b"<title>app</title>" in b"".join(r.streaming_content)
        assert c.get("/api/nope").status_code == 404
        assert c.get("/api").status_code == 404


def showdown_up() -> bool:
    try:
        socket.create_connection(("localhost", 8000), timeout=0.5).close()
        return True
    except OSError:
        return False


@pytest.mark.skipif(not showdown_up(), reason="no Showdown server on localhost:8000")
def test_full_game_on_showdown():
    """A visitor who always picks the first option plays a whole game against a (tiny, untrained) policy."""
    import torch

    from pokeml.bot import PolicyPlayer
    from pokeml.features import CATEGORIES, Vocab, featurize_battle
    from pokeml.parse import parse_log
    from pokeml.policy import PolicyNet
    from pokeml.teams import load

    vocabs = {c: Vocab() for c in CATEGORIES}
    for log in sorted((ROOT / "tests" / "data").glob("gen9ou_*.log")):
        featurize_battle(parse_log(log.read_text()), vocabs)
    vocab = {c: v.itos for c, v in vocabs.items()}
    torch.manual_seed(0)
    model = PolicyNet({c: len(v) for c, v in vocab.items()}, d=32, layers=1).eval()
    server = server_config("localhost:8000")
    teams = load("test")

    def make_bot(account, team):
        return PolicyPlayer(model=model, vocab=vocab, account_configuration=account, battle_format="gen9ou",
                            server_configuration=server, team=team, max_concurrent_battles=1)

    arena = Arena(make_bot, teams, server)
    services.set_arena(arena)
    c = APIClient()
    try:
        r = c.post("/api/battles", {"team_id": 0}, format="json")
        assert r.status_code == 201, r.content
        mid, since, log, turns = r.json()["id"], 0, [], 0
        deadline = time.time() + 300
        while time.time() < deadline:
            s = c.get(f"/api/battles/{mid}?since={since}").json()
            log += s["log"]
            since = s["log_next"]
            assert s["status"] != "error", s["error"]
            if s["status"] == "finished":
                break
            if s["status"] != "your_turn":
                time.sleep(0.05)
                continue
            opts, n = s["options"], s["decision"]
            if s["kind"] == "teampreview":
                body = {"decision": n, "lead": opts["leads"][-1]}
            elif opts["moves"]:
                body = {"decision": n, "move": opts["moves"][0]["id"], "tera": opts["can_tera"]}
            else:
                body = {"decision": n, "switch": opts["switches"][0]}
            assert c.post(f"/api/battles/{mid}/action", body, format="json").status_code == 200
            # answering the same decision twice is refused
            assert c.post(f"/api/battles/{mid}/action", body, format="json").status_code == 409
            turns += 1
        else:
            pytest.fail("game didn't finish in 5 minutes")
        assert s["result"] in ("won", "lost", "tie")
        assert turns > 3 and any(line.startswith("|turn|") for line in log)
        assert len(s["team"]) == 6 and all("hp" not in m for m in s["opponent"])  # only fractions for theirs
        assert s["team"][0]["moves"] and s["team"][0]["item"] is not None
        # the visitor never sees the bot's unrevealed moves
        assert all(len(m["moves"]) <= 4 for m in s["opponent"])
    finally:
        arena.close_all()
        services.set_arena(None)
    assert arena.count() == 0


@pytest.mark.skipif(not showdown_up(), reason="no Showdown server on localhost:8000")
def test_forfeit_while_it_is_your_turn():
    """Forfeiting while the visitor still has to choose ends the game at once (nothing waits on the choice)."""
    from poke_env.player import RandomPlayer

    from pokeml.teams import load

    server = server_config("localhost:8000")
    teams = load("test")
    arena = Arena(lambda account, team: RandomPlayer(account_configuration=account, battle_format="gen9ou",
                                                     server_configuration=server, team=team), teams, server)
    services.set_arena(arena)
    c = APIClient()
    try:
        mid = c.post("/api/battles", {"team_id": 0}, format="json").json()["id"]
        answered, deadline = 0, time.time() + 60
        while answered < 3 and time.time() < deadline:  # team preview plus two turns
            s = c.get(f"/api/battles/{mid}").json()
            if s["status"] == "your_turn":
                o = s["options"]
                body = ({"lead": o["leads"][0]} if s["kind"] == "teampreview"
                        else {"move": o["moves"][0]["id"]} if o["moves"] else {"switch": o["switches"][0]})
                c.post(f"/api/battles/{mid}/action", {"decision": s["decision"], **body}, format="json")
                answered += 1
            time.sleep(0.05)
        while c.get(f"/api/battles/{mid}").json()["status"] != "your_turn" and time.time() < deadline:
            time.sleep(0.05)
        assert c.post(f"/api/battles/{mid}/forfeit").status_code == 200
        for _ in range(40):
            s = c.get(f"/api/battles/{mid}").json()
            if s["status"] == "finished":
                break
            time.sleep(0.05)
        assert (s["status"], s["result"]) == ("finished", "lost"), s["status"]
        assert any("forfeited" in line for line in s["log"])
    finally:
        arena.close_all()
        services.set_arena(None)
