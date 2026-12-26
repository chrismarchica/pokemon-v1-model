"""Data for the team builder: legal Pokémon, their movepools, items and natures.

It comes from the Showdown checkout (scripts/export_builder.js), the same one that checks
pasted teams, so the builder offers exactly what Showdown allows. It is read once per process.
"""

from __future__ import annotations

import json
import subprocess
from functools import cache
from pathlib import Path

from django.conf import settings

from .teams import TeamError

EXPORTER = Path(__file__).resolve().parents[3] / "scripts" / "export_builder.js"


@cache
def _data() -> dict:
    showdown = settings.SHOWDOWN_DIR
    if not (showdown / "dist" / "sim").exists():
        raise TeamError([f"the team builder needs a built Showdown server at {showdown} (set SHOWDOWN_DIR)"])
    try:
        run = subprocess.run(["node", str(EXPORTER), str(showdown)], capture_output=True, text=True,
                             timeout=60, check=True)
        return json.loads(run.stdout)
    except (subprocess.SubprocessError, OSError, ValueError) as e:
        raise TeamError([f"couldn't read Showdown's data: {e}"]) from e


@cache
def dex() -> dict:
    """Everything but the movepools, which come one species at a time."""
    data = _data()
    return {"format": data["format"], "species": [{k: v for k, v in sp.items() if k != "moves"} for sp in data["species"]],
            "abilities": data["abilities"], "items": data["items"], "natures": data["natures"]}


def movepool(species_id: str) -> list[dict] | None:
    """The moves a species can use in the format, or None if it isn't offered."""
    data = _data()
    sp = next((x for x in data["species"] if x["id"] == species_id), None)
    if sp is None:
        return None
    return [{"id": m, **data["moves"][m]} for m in sp["moves"]]
