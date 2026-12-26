"""Ready-made teams for visitors to pick, and validation of pasted ones."""

from __future__ import annotations

import json
import subprocess
from functools import cache

from django.conf import settings

from pokeml.parse import to_id
from pokeml.teams import FORMAT, VALIDATOR

from . import dex

MAX_TEAM_TEXT = 10_000


class TeamError(ValueError):
    def __init__(self, errors: list[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = errors


def species(packed: str) -> list[str]:
    """Species ids of a packed team, in order (a blank species field means it matches the nickname)."""
    out = []
    for mon in packed.split("]"):
        fields = mon.split("|")
        raw = fields[1] or fields[0] if len(fields) > 1 else fields[0]
        out.append(to_id(raw))
    return out


@cache
def catalog() -> list[dict]:
    """[{"id", "name", "species", "sprites", "packed"}] from POKEML_TEAMS, in file order."""
    path = settings.POKEML_TEAMS
    if not path.exists():
        raise TeamError([f"{path} is missing: run `uv run python -m pokeml.teams` first"])
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    teams = []
    for i, r in enumerate(rows):
        ids = species(r["packed"])
        teams.append({"id": i, "name": r["name"], "species": [dex.display_name(s) for s in ids],
                      "sprites": [dex.sprite(s) for s in ids], "packed": r["packed"]})
    return teams


def validate(text: str) -> str:
    """Packed team for Showdown export text, if it is legal in gen9ou; raises TeamError otherwise."""
    if len(text) > MAX_TEAM_TEXT:
        raise TeamError([f"team text is over {MAX_TEAM_TEXT} characters"])
    showdown = settings.SHOWDOWN_DIR
    if not (showdown / "dist" / "sim").exists():
        raise TeamError([f"pasted teams can't be checked: no built Showdown server at {showdown} (set SHOWDOWN_DIR)"])
    try:
        run = subprocess.run(["node", str(VALIDATOR), str(showdown), FORMAT],
                             input=json.dumps({"name": "pasted", "team": text}) + "\n",
                             capture_output=True, text=True, timeout=30, check=True)
        result = json.loads(run.stdout)
    except (subprocess.SubprocessError, OSError, ValueError) as e:
        raise TeamError([f"team validator failed: {e}"]) from e
    if "packed" not in result:
        raise TeamError(result.get("errors") or ["team is not legal in gen9ou"])
    return result["packed"]
