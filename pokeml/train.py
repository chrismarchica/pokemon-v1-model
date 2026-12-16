"""Train the win predictor.

    uv run python -m pokeml.train --shards 0 1 --epochs 1
    uv run python -m pokeml.train --batch-size 2048 --lr 2e-3          # all built shards, on GPU
    uv run python -m pokeml.train --resume checkpoints/winpred/last.pt
"""

from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F

from .dataset import VAL_EVERY, build_global_vocab, host_batch, load_val, shard_dirs, to_device, train_batches
from .model import WinPredictor

TURN_BUCKETS = [(1, 1), (2, 5), (6, 15), (16, 30), (31, 999)]


def pick_device(name: str) -> torch.device:
    if name == "auto":
        name = "cuda" if torch.cuda.is_available() else "cpu"
    dev = torch.device(name)
    if dev.type == "cuda":
        if not torch.cuda.is_available():
            raise SystemExit("CUDA requested but not available: run `uv sync --extra cu132` and check nvidia-smi")
        p = torch.cuda.get_device_properties(dev)
        print(f"device: {p.name} (sm_{p.major}{p.minor}, {p.total_memory / 2**30:.1f} GiB), "
              f"torch {torch.__version__}, CUDA {torch.version.cuda}")
        torch.backends.cudnn.benchmark = True
    else:
        print(f"device: cpu ({torch.get_num_threads()} threads), torch {torch.__version__}")
    return dev


def heuristic_baseline(val) -> float:
    """Predict whoever has more mons alive, tie-broken by total HP."""
    alive = 1 - val["mon_f"][..., 1].astype(np.float32)        # [N,2,6]
    hp = val["mon_f"][..., 0].astype(np.float32)
    score = (alive[:, 0].sum(-1) - alive[:, 1].sum(-1)) * 10 + (hp[:, 0].sum(-1) - hp[:, 1].sum(-1))
    pred_p1 = np.where(score == 0, np.random.default_rng(0).random(len(score)) < 0.5, score > 0)
    return float((pred_p1 == (val["winner"] == 0)).mean())


@torch.no_grad()
def evaluate(model, val, device: torch.device, amp: bool, batch_size: int = 8192) -> dict:
    """Symmetric eval: average P(p1 wins) from both perspectives."""
    model.eval()
    n = len(val["winner"])
    probs = np.zeros(n, np.float32)
    for s in range(0, n, batch_size):
        idx = np.arange(s, min(s + batch_size, n))
        hb = host_batch(val, idx)
        with torch.autocast(device.type, dtype=torch.float16, enabled=amp):
            p1 = torch.sigmoid(model(to_device(hb, device)).float())
            p2 = torch.sigmoid(model(to_device(hb, device, torch.ones(len(idx), dtype=torch.bool))).float())
        probs[idx] = ((p1 + 1 - p2) / 2).cpu().numpy()
    model.train()
    y = (val["winner"] == 0).astype(np.float32)
    eps = 1e-6
    ll = -(y * np.log(probs + eps) + (1 - y) * np.log(1 - probs + eps))
    acc = (probs > 0.5) == (y > 0.5)
    out = {"acc": float(acc.mean()), "logloss": float(ll.mean())}
    for lo, hi in TURN_BUCKETS:
        m = (val["turn"] >= lo) & (val["turn"] <= hi)
        out[f"acc_t{lo}-{hi}"] = float(acc[m].mean()) if m.any() else float("nan")
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--shards", nargs="*", type=int, default=None, help="default: all built shards")
    ap.add_argument("--epochs", type=int, default=1)
    ap.add_argument("--max-steps", type=int, default=0)
    ap.add_argument("--batch-size", type=int, default=512)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--d", type=int, default=128)
    ap.add_argument("--layers", type=int, default=4)
    ap.add_argument("--eval-every", type=int, default=1000)
    ap.add_argument("--shards-in-memory", type=int, default=2,
                    help="shards shuffled together; host RAM ~ (this + 1) GB")
    ap.add_argument("--val-per-shard", type=int, default=20_000)
    ap.add_argument("--device", default="auto", help="auto | cuda | cuda:0 | cpu")
    ap.add_argument("--no-amp", action="store_true", help="disable fp16 mixed precision on CUDA")
    ap.add_argument("--compile", action="store_true", help="torch.compile the model")
    ap.add_argument("--resume", default=None, help="path to a last.pt to continue from")
    ap.add_argument("--out", default="checkpoints/winpred")
    args = ap.parse_args()

    torch.manual_seed(0)
    device = pick_device(args.device)
    amp = device.type == "cuda" and not args.no_amp

    dirs = shard_dirs(args.shards)
    if not dirs:
        raise SystemExit("no built shards in data/processed (see README)")
    print(f"{len(dirs)} shards")
    vocab = build_global_vocab(dirs)
    if args.resume:  # keep the checkpoint's vocab so embeddings line up
        vocab = json.loads((Path(args.resume).parent / "vocab.json").read_text())
    sizes = {c: len(v) for c, v in vocab.items()}
    print("vocab sizes", sizes)

    val = load_val(dirs, vocab, max_per_shard=args.val_per_shard)
    print(f"val: {len(val['winner'])} snapshots from {len(np.unique(val['gid']))} battles; "
          f"heuristic baseline acc {heuristic_baseline(val):.4f}")

    model = WinPredictor(sizes, d=args.d, layers=args.layers).to(device)
    print(f"{sum(p.numel() for p in model.parameters()) / 1e6:.2f}M params")
    opt = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=0.01,
                            fused=device.type == "cuda")
    scaler = torch.amp.GradScaler(device.type, enabled=amp)

    # rough step count for the cosine schedule
    n_train = sum(np.load(d / "winner.npy", mmap_mode="r").shape[0] for d in dirs) * (1 - 1 / VAL_EVERY)
    total = args.max_steps or int(args.epochs * n_train / args.batch_size)
    warmup = max(1, min(1000, total // 10))
    sched = torch.optim.lr_scheduler.LambdaLR(
        opt, lambda s: min(1, (s + 1) / warmup) * 0.5 * (1 + math.cos(math.pi * min(s / total, 1))))

    step, best, start_epoch = 0, float("inf"), 0
    if args.resume:
        ck = torch.load(args.resume, map_location=device)
        model.load_state_dict(ck["model"])
        opt.load_state_dict(ck["opt"])
        sched.load_state_dict(ck["sched"])
        scaler.load_state_dict(ck["scaler"])
        step, best, start_epoch = ck["step"], ck["best"], ck["epoch"]
        print(f"resumed from {args.resume} at step {step} (epoch {start_epoch}), best logloss {best:.4f}")

    fwd = torch.compile(model) if args.compile else model

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "vocab.json").write_text(json.dumps(vocab))
    (out / "config.json").write_text(json.dumps({"d": args.d, "layers": args.layers, "vocab_sizes": sizes}))

    def save_last(epoch: int) -> None:
        torch.save({"model": model.state_dict(), "opt": opt.state_dict(), "sched": sched.state_dict(),
                    "scaler": scaler.state_dict(), "step": step, "best": best, "epoch": epoch},
                   out / "last.pt")

    t0, t_step0, run_loss, n_loss = time.time(), step, torch.zeros((), device=device), 0
    for epoch in range(start_epoch, args.epochs):
        for batch in train_batches(dirs, vocab, args.batch_size, device, args.shards_in_memory):
            with torch.autocast(device.type, dtype=torch.float16, enabled=amp):
                logits = fwd(batch)
            loss = F.binary_cross_entropy_with_logits(logits.float(), batch["y"])
            opt.zero_grad(set_to_none=True)
            scaler.scale(loss).backward()
            scaler.unscale_(opt)
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            scaler.step(opt)
            scaler.update()
            sched.step()
            step += 1
            run_loss += loss.detach()  # no .item(): avoids a GPU sync every step
            n_loss += 1
            if step % args.eval_every == 0 or step == total:
                m = evaluate(model, val, device, amp)
                rate = (step - t_step0) * args.batch_size / (time.time() - t0)
                mem = (f" | {torch.cuda.max_memory_allocated(device) / 2**30:.2f} GiB GPU"
                       if device.type == "cuda" else "")
                print(f"ep {epoch} step {step}/{total} train_loss {run_loss.item() / n_loss:.4f} "
                      + " ".join(f"{k} {v:.4f}" for k, v in m.items())
                      + f" | {rate:.0f} samples/s{mem}", flush=True)
                run_loss.zero_()
                n_loss = 0
                if m["logloss"] < best:
                    best = m["logloss"]
                    torch.save(model.state_dict(), out / "model.pt")
                save_last(epoch)
            if step >= total:
                break
        if step >= total:
            break
        save_last(epoch + 1)
    print(f"done, best val logloss {best:.4f}")


if __name__ == "__main__":
    main()
