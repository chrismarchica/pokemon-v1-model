"""Decision batches for imitation learning, from shards built with decisions.

A training row is one decision: the snapshot the player chose in, seen from
that player's side, with their own side filled in from hindsight (everything
the battle revealed about their team), the action they took and whether they
went on to win. Same memory approach as dataset.py: compact dtypes on the host,
upcasting and the side flip happen on the device per batch.
"""

from __future__ import annotations

import queue
import threading
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import torch

from .dataset import _remap_ints, _shard_lut, _split_mask, to_device
from .features import HIND_COLS, NONE, SPECIAL

SNAP_ARRAYS = ["ints", "mon_f", "side_f", "field_f", "turn", "winner", "kind"]
UNK_ID, NONE_ID = SPECIAL.index("<unk>"), SPECIAL.index(NONE)


def load_decisions(dirs: list[Path], vocab, split: str, max_battles_per_shard: int | None = None
                   ) -> dict[str, np.ndarray]:
    """Snapshots, decisions and hindsight of `split` from several shards, ids mapped onto `vocab`."""
    parts = []
    n_snap = n_dec = 0
    for d in dirs:
        if not (d / "dec_action.npy").exists():
            raise SystemExit(f"{d} has no decisions: rebuild it with pokeml.build_dataset")
        battle = np.load(d / "battle.npy")
        m, _ = _split_mask(d, battle, split)
        if max_battles_per_shard:
            m &= np.isin(battle, np.unique(battle[m])[:max_battles_per_shard])
        ds = np.load(d / "dec_snap.npy")
        keep = m[ds]
        parts.append((d, m, ds, keep, battle))
        n_snap += int(m.sum())
        n_dec += int(keep.sum())

    out: dict[str, np.ndarray] = {}
    out["dec_row"] = np.empty(n_dec, np.int32)
    out["dec_side"] = np.empty(n_dec, np.int8)
    out["dec_action"] = np.empty(n_dec, np.int8)
    out["hb"] = np.empty(n_snap, np.int32)  # hindsight row of each snapshot's battle
    pos = dpos = hpos = 0
    for d, m, ds, keep, battle in parts:
        k, kd = int(m.sum()), int(keep.sum())
        lut = _shard_lut(d, vocab)
        for name in SNAP_ARRAYS:
            src = np.load(d / f"{name}.npy", mmap_mode="r")
            if name not in out:
                out[name] = np.empty((n_snap, *src.shape[1:]), src.dtype)
            out[name][pos:pos + k] = src[m]
        _remap_ints(out["ints"][pos:pos + k], lut)
        new_row = np.full(len(m), -1, np.int64)
        new_row[m] = np.arange(pos, pos + k)
        out["dec_row"][dpos:dpos + kd] = new_row[ds[keep]]
        out["dec_side"][dpos:dpos + kd] = np.load(d / "dec_side.npy")[keep]
        out["dec_action"][dpos:dpos + kd] = np.load(d / "dec_action.npy")[keep]
        out["hb"][pos:pos + k] = battle[m] + hpos
        hind = np.load(d / "hind.npy")                                 # [battles, 2, 6, N_HIND]
        cols = np.array(HIND_COLS)
        hind = lut[cols[None, None, None, :], hind]                    # local -> global ids per column
        out.setdefault("hind_parts", []).append(hind)
        pos, dpos, hpos = pos + k, dpos + kd, hpos + len(hind)
    out["hind"] = np.concatenate(out.pop("hind_parts")) if parts else np.zeros((0, 2, 6, len(HIND_COLS)), np.int16)
    return out


def host_batch(a: dict[str, np.ndarray], idx: np.ndarray, pin: bool = False) -> dict[str, torch.Tensor]:
    """Decision rows idx -> compact CPU tensors, the actor's own side filled from hindsight."""
    idx = np.sort(idx)
    rows = a["dec_row"][idx]
    side = a["dec_side"][idx].astype(np.int64)
    ints = a["ints"][rows]                                             # [B,2,6,8] int16 copy
    h = a["hind"][a["hb"][rows], side]                                 # [B,6,N_HIND]
    b = np.arange(len(idx))
    own = ints[b, side]                                                # [B,6,8] copy
    item, h_item = own[..., 1], h[..., 0]
    own[..., 1] = np.where((item == NONE_ID) | (h_item <= UNK_ID), item, h_item)  # keep "knocked off"
    own[..., 2] = np.where(h[..., 1] > UNK_ID, h[..., 1], own[..., 2])
    has = (h[..., 2:] > 0).sum(-1) >= (own[..., 4:] > 0).sum(-1)       # hindsight extends what's known
    own[..., 4:] = np.where(has[..., None], h[..., 2:], own[..., 4:])
    ints[b, side] = own
    out = {"ints": torch.from_numpy(ints), "side": torch.from_numpy(side.astype(np.int8)),
           "action": torch.from_numpy(a["dec_action"][idx].astype(np.int64))}
    for k in ["mon_f", "side_f", "field_f", "turn", "winner", "kind"]:
        out[k] = torch.from_numpy(a[k][rows])
    if pin:
        out = {k: v.pin_memory() for k, v in out.items()}
    return out


def to_device_policy(hb: dict[str, torch.Tensor], device: torch.device) -> dict[str, torch.Tensor]:
    """Upcast on the device and flip so side 0 is the actor; y = 1 if the actor won."""
    swap = hb["side"].to(device) == 1
    out = to_device(hb, device, swap)
    nb = device.type == "cuda"
    out["kind"] = hb["kind"].to(device, non_blocking=nb).long()
    out["action"] = hb["action"].to(device, non_blocking=nb)
    return out


def _prefetch(gen: Iterator, size: int) -> Iterator:
    """Run a generator in a background thread, `size` items ahead."""
    q: queue.Queue = queue.Queue(maxsize=size)
    done, err, stop = object(), [], threading.Event()

    def worker():
        try:
            for item in gen:
                while not stop.is_set():
                    try:
                        q.put(item, timeout=0.5)
                        break
                    except queue.Full:
                        pass
                if stop.is_set():
                    return
        except BaseException as e:
            err.append(e)
        finally:
            q.put(done)

    t = threading.Thread(target=worker, daemon=True)
    t.start()
    try:
        while (item := q.get()) is not done:
            yield item
        if err:
            raise err[0]
    finally:
        stop.set()
        while t.is_alive():
            try:
                q.get_nowait()
            except queue.Empty:
                t.join(timeout=0.1)


def train_batches(dirs: list[Path], vocab, batch_size: int, device: torch.device, shards_in_memory: int = 2,
                  rng=None, prefetch: int = 8) -> Iterator[dict[str, torch.Tensor]]:
    """One epoch of shuffled decision batches on `device`."""
    rng = rng or np.random.default_rng()
    pin = device.type == "cuda"

    def host():
        order = rng.permutation(len(dirs))
        for start in range(0, len(order), shards_in_memory):
            a = load_decisions([dirs[i] for i in order[start:start + shards_in_memory]], vocab, "train")
            perm = rng.permutation(len(a["dec_action"]))
            for s in range(0, len(perm) - batch_size + 1, batch_size):
                yield host_batch(a, perm[s:s + batch_size], pin)
            del a

    for hb in _prefetch(host(), prefetch):
        yield to_device_policy(hb, device)
