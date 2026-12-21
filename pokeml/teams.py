"""Gen 9 OU team pools for live battles.

    uv run python -m pokeml.teams                     # download, validate, split
    uv run python -m pokeml.teams --showdown ~/pokemon-showdown

Teams come from the `jakegrigsby/metamon-teams` dataset on Hugging Face:
  * competitive  ~16 expert-made sample teams: all held out for testing
  * hl_05_26     ~43k teams predicted from high-ladder replays: 1 in 20 held out

Every team is checked against the local Showdown server's current gen9ou rules
(scripts/validate_teams.js), since older teams may have gone illegal. Output:
data/teams/train.jsonl and data/teams/test.jsonl, one {"name", "packed"} per line.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import subprocess
import tarfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from huggingface_hub import hf_hub_download
from poke_env.teambuilder import Teambuilder

REPO = "jakegrigsby/metamon-teams"
SETS = ["competitive", "hl_05_26"]
FORMAT = "gen9ou"
TEAMS = Path("data/teams")
VALIDATOR = Path(__file__).resolve().parent.parent / "scripts" / "validate_teams.js"
TEST_EVERY = 20


def default_showdown_dir() -> Path:
    return Path(os.environ.get("SHOWDOWN_DIR", Path.home() / "pokemon-showdown"))


def _is_test(set_name: str, name: str) -> bool:
    if set_name == "competitive":
        return True
    return int(hashlib.sha1(name.encode()).hexdigest(), 16) % TEST_EVERY == 0


def download(set_name: str) -> list[dict]:
    """Return [{"name", "team"}] for one team set, extracting it under data/teams/raw."""
    raw = TEAMS / "raw"
    tgz = hf_hub_download(REPO, f"{set_name}/{FORMAT}.tar.gz", repo_type="dataset", local_dir=raw)
    out_dir = raw / set_name / "extracted"
    if not out_dir.exists():
        with tarfile.open(tgz) as tf:
            tf.extractall(out_dir, filter="data")  # "data" filter blocks path tricks in the archive
    files = sorted(out_dir.rglob(f"*.{FORMAT}_team"))
    return [{"name": f"{set_name}/{f.stem}", "team": f.read_text()} for f in files]


def validate(teams: list[dict], showdown: Path, procs: int = 4) -> list[dict]:
    """Run every team through Showdown's validator, split across a few Node processes."""
    if not (showdown / "dist" / "sim").exists():
        raise SystemExit(f"no built Showdown server at {showdown} (see README: Showdown server)")
    procs = max(1, min(procs, len(teams) // 500 or 1))
    chunks = [teams[i::procs] for i in range(procs)]
    with ThreadPoolExecutor(procs) as ex:
        outs = ex.map(lambda chunk: subprocess.run(
            ["node", str(VALIDATOR), str(showdown), FORMAT], input="".join(json.dumps(t) + "\n" for t in chunk),
            capture_output=True, text=True, check=True).stdout, chunks)
        return [json.loads(line) for out in outs for line in out.splitlines() if line.strip()]


def build(showdown: Path) -> None:
    TEAMS.mkdir(parents=True, exist_ok=True)
    splits: dict[str, list[dict]] = {"train": [], "test": []}
    for set_name in SETS:
        teams = download(set_name)
        results = validate(teams, showdown)
        ok = [r for r in results if "packed" in r]
        errors = Counter(e.split(".")[0][:60] for r in results for e in r.get("errors", [])[:1])
        print(f"{set_name}: {len(ok)}/{len(results)} legal; top problems {dict(errors.most_common(3))}")
        for r in ok:
            splits["test" if _is_test(set_name, r["name"]) else "train"].append(r)
    for split, rows in splits.items():
        path = TEAMS / f"{split}.jsonl"
        path.write_text("".join(json.dumps(r) + "\n" for r in rows))
        print(f"{path}: {len(rows)} teams")


def load(split: str) -> list[str]:
    """Packed teams for 'train' or 'test'."""
    path = TEAMS / f"{split}.jsonl"
    if not path.exists():
        raise SystemExit(f"{path} missing: run `uv run python -m pokeml.teams` first")
    return [json.loads(line)["packed"] for line in path.read_text().splitlines() if line.strip()]


class TeamPool(Teambuilder):
    """Hands poke-env a random team from a split for every battle."""

    def __init__(self, split: str = "train", seed: int | None = None) -> None:
        self.teams = load(split)
        self.rng = random.Random(seed)

    def yield_team(self) -> str:
        return self.rng.choice(self.teams)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--showdown", type=Path, default=default_showdown_dir(),
                    help="Showdown checkout (default: $SHOWDOWN_DIR or ~/pokemon-showdown)")
    build(ap.parse_args().showdown)


if __name__ == "__main__":
    main()
