"""Download Gen 9 OU replay shards and convert them to snapshot arrays.

    uv run python -m pokeml.build_dataset --shards 0 1
    uv run python -m pokeml.build_dataset --shards 0-34 --workers 2

Memory: each worker peaks around 2.5 GB (the finished shard is ~0.95 GB and
is concatenated once at the end). Budget workers ~= free RAM in GB / 3.

Each shard becomes data/processed/shard_XXX/ with one .npy per array plus
vocab.json: per-snapshot arrays (DTYPES), per-decision arrays (DEC_DTYPES:
snapshot row, side, action) and hind.npy, one row per battle. Shards built
before decisions were recorded (no dec_action.npy) are rebuilt in place. Ids in a shard are local to that shard's vocab; the loader maps
them onto a global vocab (see dataset.py).
"""

from __future__ import annotations

import argparse
import json
import shutil
import time
from collections import Counter
from collections.abc import Iterable
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
from huggingface_hub import hf_hub_download

from .features import CATEGORIES, Vocab, featurize_battle
from .parse import ParseError, parse_log

REPO = "jakegrigsby/metamon-raw-replays"
RAW = Path("data/raw")
OUT = Path("data/processed")
GEN9OU_SHARDS = range(0, 35)  # shards 0-34 hold gen9ou (34 also has a little gen1)

DTYPES = {"ints": np.int16, "mon_f": np.float16, "side_f": np.float16, "field_f": np.float16,
          "turn": np.int16, "winner": np.int8, "battle": np.int32, "rating": np.int16, "kind": np.int8}
DEC_DTYPES = {"dec_snap": np.int32, "dec_side": np.int8, "dec_action": np.int8}


def is_built(out: Path) -> bool:
    return (out / "vocab.json").exists() and (out / "dec_action.npy").exists()


def write_shard(out: Path, replays: Iterable[tuple[str, str, object]]) -> str:
    """Parse and featurize (id, log, rating) replays into the shard folder `out`."""
    vocabs = {c: Vocab() for c in CATEGORIES}
    chunks: dict[str, list[np.ndarray]] = {k: [] for k in [*DTYPES, *DEC_DTYPES, "hind"]}
    n_snap = 0
    errors: Counter[str] = Counter()
    ids = []
    n_rows = 0
    for rid, log, rating in replays:
        n_rows += 1
        try:
            b = parse_log(log)
        except ParseError as e:
            errors[str(e).split(" ")[0][:30]] += 1
            continue
        if len(b.snapshots) < 2:
            errors["too short"] += 1
            continue
        arrs = featurize_battle(b, vocabs)
        T = len(b.snapshots)
        r = int(rating) if rating and str(rating).isdigit() else 0
        arrs["battle"] = np.full(T, len(ids), np.int32)
        arrs["rating"] = np.full(T, r, np.int16)
        arrs["dec_snap"] = arrs["dec_snap"] + n_snap  # battle-local -> shard row
        ids.append(rid)
        n_snap += T
        for k, v in arrs.items():  # store compact right away
            dt = DTYPES.get(k) or DEC_DTYPES.get(k) or np.int16
            chunks[k].append((v[None] if k == "hind" else v).astype(dt, copy=False))

    # build next to the old shard, then swap, so an interrupted rebuild keeps the old one
    tmp = out.with_name(out.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    for k in chunks:
        np.save(tmp / f"{k}.npy", np.concatenate(chunks[k]))
        chunks[k] = []  # free as we go
    (tmp / "battle_ids.json").write_text(json.dumps(ids))
    # written last: its presence marks the shard as complete
    (tmp / "vocab.json").write_text(json.dumps(
        {c: {"itos": v.itos, "counts": dict(v.counts)} for c, v in vocabs.items()}))
    shutil.rmtree(out, ignore_errors=True)
    tmp.rename(out)
    n = np.load(out / "winner.npy", mmap_mode="r").shape[0]
    n_dec = np.load(out / "dec_action.npy", mmap_mode="r").shape[0]
    return (f"{len(ids)}/{n_rows} battles, {n} snapshots, {n_dec} decisions, "
            f"skipped {dict(errors.most_common(5))}")


def build_shard(shard: int) -> str:
    out = OUT / f"shard_{shard:03d}"
    if is_built(out):
        return f"shard {shard}: already built"
    t0 = time.time()
    path = hf_hub_download(REPO, f"data/train-{shard:05d}-of-00046.parquet", repo_type="dataset", local_dir=RAW)

    def replays():
        # stream ~1k replays at a time instead of loading every log into pandas
        pf = pq.ParquetFile(path)
        for rb in pf.iter_batches(batch_size=1024, columns=["id", "formatid", "log", "rating"]):
            cols = rb.to_pydict()
            for rid, fmt, log, rating in zip(cols["id"], cols["formatid"], cols["log"], cols["rating"]):
                if fmt == "gen9ou":
                    yield rid, log, rating

    stats = write_shard(out, replays())
    return f"shard {shard}: {stats}, {time.time() - t0:.0f}s"


def parse_range(specs: list[str]) -> list[int]:
    out = []
    for s in specs:
        a, _, b = s.partition("-")
        out += list(range(int(a), int(b or a) + 1))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--shards", nargs="+", default=["0-34"])
    ap.add_argument("--workers", type=int, default=2, help="~3 GB RAM each")
    args = ap.parse_args()
    shards = parse_range(args.shards)
    if args.workers <= 1:
        for sh in shards:
            print(build_shard(sh), flush=True)
        return
    # maxtasksperchild=1: each shard gets a fresh process, so memory is returned to the OS
    with Pool(min(args.workers, len(shards)), maxtasksperchild=1) as pool:
        for msg in pool.imap_unordered(build_shard, shards):
            print(msg, flush=True)


if __name__ == "__main__":
    main()
