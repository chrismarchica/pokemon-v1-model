"""Load processed shards, unify vocabs, and serve shuffled training batches.

Memory notes (this is what took down WSL before):
  * Arrays stay in their on-disk dtypes (int16 / float16) in host RAM. One
    shard is ~0.95 GB that way; upcasting to int64/float32 on the CPU made it ~2.5 GB.
  * Shards are opened with mmap and only the rows we keep are copied, straight
    into one preallocated buffer, so there is no extra concatenate copy.
  * Upcasting and the side swap happen on the device (GPU) per batch.
Peak host RAM for training is about (shards_in_memory + 1) GB.
"""

from __future__ import annotations

import json
import queue
import threading
from collections import Counter
from pathlib import Path

import numpy as np
import torch

from .features import CATEGORIES, INT_COLS, SPECIAL

PROCESSED = Path("data/processed")
ARRAYS = ["ints", "mon_f", "side_f", "field_f", "turn", "winner", "battle", "rating"]
BATCH_KEYS = ["ints", "mon_f", "side_f", "field_f", "winner", "turn"]
VAL_EVERY = 50  # 1 in 50 battles goes to validation


def shard_dirs(shards: list[int] | None = None) -> list[Path]:
    dirs = sorted(d for d in PROCESSED.glob("shard_*")
                  if d.name[6:].isdigit() and (d / "vocab.json").exists())
    if shards is not None:
        dirs = [d for d in dirs if int(d.name[6:]) in shards]
    return dirs


def build_global_vocab(dirs: list[Path], min_count: int = 50) -> dict[str, list[str]]:
    """Merge shard vocabs; tokens seen fewer than min_count times become UNK."""
    counts = {c: Counter() for c in CATEGORIES}
    for d in dirs:
        v = json.loads((d / "vocab.json").read_text())
        for c in CATEGORIES:
            counts[c].update(v[c]["counts"])
    out = {}
    for c in CATEGORIES:
        keep = sorted(t for t, n in counts[c].items() if n >= min_count and t not in SPECIAL)
        out[c] = SPECIAL + keep
    return out


def _shard_lut(d: Path, vocab: dict[str, list[str]]) -> np.ndarray:
    """[N_INT, local_vocab_size] int16 table mapping local ids -> global ids per column."""
    local = json.loads((d / "vocab.json").read_text())
    stoi = {c: {s: i for i, s in enumerate(vocab[c])} for c in CATEGORIES}
    size = max(len(local[c]["itos"]) for c in CATEGORIES)
    lut = np.zeros((len(INT_COLS), size), np.int16)
    for col, c in enumerate(INT_COLS):
        for i, s in enumerate(local[c]["itos"]):
            lut[col, i] = stoi[c].get(s, 1)  # 1 = UNK
    return lut


def _split_mask(d: Path, battle: np.ndarray, split: str) -> tuple[np.ndarray, np.ndarray]:
    # stable battle id across shards for the train/val split
    gid = int(d.name[6:]) * 1_000_000 + battle.astype(np.int64)
    is_val = (gid * 2654435761 % 2**32) % VAL_EVERY == 0
    return (is_val if split == "val" else ~is_val), gid


def _remap_ints(ints: np.ndarray, lut: np.ndarray, chunk: int = 200_000) -> np.ndarray:
    """Apply the per-column LUT in place, in chunks, staying int16."""
    cols = np.arange(lut.shape[0])
    for s in range(0, len(ints), chunk):
        ints[s:s + chunk] = lut[cols, ints[s:s + chunk]]
    return ints


def load_shards(dirs: list[Path], vocab, split: str, max_battles_per_shard: int | None = None
                ) -> dict[str, np.ndarray]:
    """Load the rows of `split` from several shards into one compact buffer."""
    masks, gids = [], []
    for d in dirs:
        battle = np.load(d / "battle.npy")
        m, gid = _split_mask(d, battle, split)
        if max_battles_per_shard:
            first = np.unique(battle[m])[:max_battles_per_shard]
            m &= np.isin(battle, first)
        masks.append(m)
        gids.append(gid[m])
    n = sum(int(m.sum()) for m in masks)

    out: dict[str, np.ndarray] = {}
    pos = 0
    for d, m in zip(dirs, masks):
        k = int(m.sum())
        lut = _shard_lut(d, vocab)
        for name in ARRAYS:
            src = np.load(d / f"{name}.npy", mmap_mode="r")
            if name not in out:
                out[name] = np.empty((n, *src.shape[1:]), src.dtype)
            out[name][pos:pos + k] = src[m]  # copies only kept rows
        _remap_ints(out["ints"][pos:pos + k], lut)
        pos += k
    out["gid"] = np.concatenate(gids)
    return out


def host_batch(a: dict[str, np.ndarray], idx: np.ndarray, pin: bool = False) -> dict[str, torch.Tensor]:
    """Gather rows on the CPU, still compact (int16/fp16)."""
    idx = np.sort(idx)  # sequential-ish memory access; order within a batch doesn't matter
    out = {k: torch.from_numpy(a[k][idx]) for k in BATCH_KEYS}
    if pin:
        out = {k: v.pin_memory() for k, v in out.items()}
    return out


def to_device(hb: dict[str, torch.Tensor], device: torch.device, swap: torch.Tensor | None = None
              ) -> dict[str, torch.Tensor]:
    """Move a compact batch to `device`, upcast, and optionally swap sides.

    After swapping, side 0 is the player we predict for. Label y = 1 if side 0 wins.
    swap: bool [B] on any device, or None.
    """
    nb = device.type == "cuda"
    ints = hb["ints"].to(device, non_blocking=nb).long()
    mon_f = hb["mon_f"].to(device, non_blocking=nb).float()
    side_f = hb["side_f"].to(device, non_blocking=nb).float()
    y = (hb["winner"].to(device, non_blocking=nb) == 0).float()
    if swap is not None:
        swap = swap.to(device)
        ints = torch.where(swap[:, None, None, None], ints.flip(1), ints)
        mon_f = torch.where(swap[:, None, None, None], mon_f.flip(1), mon_f)
        side_f = torch.where(swap[:, None, None], side_f.flip(1), side_f)
        y = torch.where(swap, 1 - y, y)
    return {
        "ints": ints,
        "mon_f": mon_f,
        "side_f": side_f,
        "field_f": hb["field_f"].to(device, non_blocking=nb).float(),
        "y": y,
        "turn": hb["turn"].to(device, non_blocking=nb).long(),
    }


def _train_host_batches(dirs: list[Path], vocab, batch_size: int, shards_in_memory: int, rng, pin: bool):
    order = rng.permutation(len(dirs))
    for start in range(0, len(order), shards_in_memory):
        group = [dirs[i] for i in order[start:start + shards_in_memory]]
        a = load_shards(group, vocab, "train")
        perm = rng.permutation(len(a["winner"]))
        for b in range(0, len(perm) - batch_size + 1, batch_size):
            yield host_batch(a, perm[b:b + batch_size], pin)
        del a


def train_batches(dirs: list[Path], vocab, batch_size: int, device: torch.device,
                  shards_in_memory: int = 2, rng=None, prefetch: int = 8):
    """One epoch of device batches with random side swaps.

    A background thread gathers + pins the next batches (and loads the next
    shard group) while the GPU works on the current one.
    """
    rng = rng or np.random.default_rng()
    pin = device.type == "cuda"
    q: queue.Queue = queue.Queue(maxsize=prefetch)
    done = object()
    err: list[BaseException] = []
    stop = threading.Event()

    def worker():
        try:
            for hb in _train_host_batches(dirs, vocab, batch_size, shards_in_memory, rng, pin):
                while not stop.is_set():
                    try:
                        q.put(hb, timeout=0.5)
                        break
                    except queue.Full:
                        pass
                if stop.is_set():
                    return
        except BaseException as e:  # surface loader errors in the main thread
            err.append(e)
        finally:
            q.put(done)

    t = threading.Thread(target=worker, daemon=True)
    t.start()
    try:
        while (hb := q.get()) is not done:
            swap = torch.rand(hb["winner"].shape[0], device=device) < 0.5
            yield to_device(hb, device, swap)
        if err:
            raise err[0]
    finally:
        stop.set()
        while t.is_alive():  # drain so the worker can exit
            try:
                q.get_nowait()
            except queue.Empty:
                t.join(timeout=0.1)


def load_val(dirs: list[Path], vocab, max_per_shard: int | None = None) -> dict[str, np.ndarray]:
    """Validation snapshots; max_per_shard caps snapshots (~24 per battle)."""
    max_battles = max_per_shard // 24 if max_per_shard else None
    return load_shards(dirs, vocab, "val", max_battles)
