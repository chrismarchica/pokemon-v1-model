"""Imitation learning: train PolicyNet to pick the move human players picked.

    uv run python -m pokeml.train_policy --init checkpoints/winpred --batch-size 2048 --lr 1e-3
    uv run python -m pokeml.train_policy --resume checkpoints/policy/last.pt

Loss = cross-entropy on the human's action (illegal actions masked) +
value_weight * BCE on whether that player won. --init starts the encoder and
value head from a trained win model (and uses its vocab, so embeddings line up).
Checkpoints: model.pt is the best val action loss, last.pt the full state for --resume.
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

from .dataset import VAL_EVERY, build_global_vocab, shard_dirs
from .features import A_SWITCH, A_TERA
from .policy import NEG, PolicyNet
from .policy_data import host_batch, load_decisions, to_device_policy, train_batches
from .train import pick_device


@torch.no_grad()
def evaluate(model, val, device: torch.device, amp: bool, batch_size: int = 8192) -> dict:
    model.eval()
    n = len(val["dec_action"])
    nll = correct = v_ll = v_acc = 0.0
    n_legal = skipped = 0.0
    by = {"move": [0, 0], "tera": [0, 0], "switch": [0, 0], "forced": [0, 0]}
    for s in range(0, n, batch_size):
        idx = np.arange(s, min(s + batch_size, n))
        b = to_device_policy(host_batch(val, idx), device)
        with torch.autocast(device.type, dtype=torch.float16, enabled=amp):
            logits, value = model(b)
        logits, value = logits.float(), value.float()
        a = b["action"].clone()
        illegal = logits.gather(1, a[:, None]).squeeze(1) <= NEG / 2  # ~0.15% (Illusion, revivals)
        skipped += illegal.sum().item()
        a[illegal] = logits[illegal].argmax(-1)  # count them as neither right nor costly
        hit_ok = ~illegal
        nll += F.cross_entropy(logits, a, reduction="sum").item()
        hit = (logits.argmax(-1) == a) & hit_ok
        correct += hit.sum().item()
        n_legal += (logits > NEG / 2).sum(-1).float().reciprocal().sum().item()  # random-legal accuracy
        v_ll += F.binary_cross_entropy_with_logits(value, b["y"], reduction="sum").item()
        v_acc += ((value > 0) == (b["y"] > 0.5)).sum().item()
        groups = {"move": (a < A_TERA) & (b["kind"] == 0), "tera": (a >= A_TERA) & (a < A_SWITCH),
                  "switch": (a >= A_SWITCH) & (b["kind"] == 0), "forced": b["kind"] == 1}
        for k, m in groups.items():
            by[k][0] += hit[m].sum().item()
            by[k][1] += m.sum().item()
    model.train()
    out = {"skipped": skipped / n, "acc": correct / n, "nll": nll / n, "random_acc": n_legal / n, "value_ll": v_ll / n, "value_acc": v_acc / n}
    for k, (h, c) in by.items():
        out[f"acc_{k}"] = h / c if c else float("nan")
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--shards", nargs="*", type=int, default=None, help="default: all built shards")
    ap.add_argument("--init", type=Path, default=None, help="win-model folder (model.pt, vocab.json, config.json)")
    ap.add_argument("--epochs", type=int, default=1)
    ap.add_argument("--max-steps", type=int, default=0)
    ap.add_argument("--batch-size", type=int, default=512)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--value-weight", type=float, default=0.5)
    ap.add_argument("--d", type=int, default=128)
    ap.add_argument("--layers", type=int, default=4)
    ap.add_argument("--eval-every", type=int, default=1000)
    ap.add_argument("--shards-in-memory", type=int, default=2)
    ap.add_argument("--val-battles-per-shard", type=int, default=800)
    ap.add_argument("--device", default="auto")
    ap.add_argument("--no-amp", action="store_true")
    ap.add_argument("--resume", default=None)
    ap.add_argument("--out", default="checkpoints/policy")
    args = ap.parse_args()

    torch.manual_seed(0)
    device = pick_device(args.device)
    amp = device.type == "cuda" and not args.no_amp

    dirs = shard_dirs(args.shards)
    if not dirs:
        raise SystemExit("no built shards in data/processed (see README)")
    print(f"{len(dirs)} shards")
    if args.resume:
        vocab_from = Path(args.resume).parent
    elif args.init:
        vocab_from = args.init
    else:
        vocab_from = None
    if vocab_from:
        vocab = json.loads((vocab_from / "vocab.json").read_text())
        if args.init and not args.resume:  # architecture must match the win model's
            cfg = json.loads((args.init / "config.json").read_text())
            args.d, args.layers = cfg["d"], cfg["layers"]
    else:
        vocab = build_global_vocab(dirs)
    sizes = {c: len(v) for c, v in vocab.items()}
    print("vocab sizes", sizes)

    val = load_decisions(dirs, vocab, "val", args.val_battles_per_shard)
    print(f"val: {len(val['dec_action'])} decisions")

    model = PolicyNet(sizes, d=args.d, layers=args.layers).to(device)
    if args.init and not args.resume:
        missing, unexpected = model.load_state_dict(
            torch.load(args.init / "model.pt", map_location=device), strict=False)
        assert not unexpected, unexpected
        print(f"init from {args.init}: new layers {sorted({k.split('.')[0] for k in missing})}")
    print(f"{sum(p.numel() for p in model.parameters()) / 1e6:.2f}M params")
    opt = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=0.01, fused=device.type == "cuda")
    scaler = torch.amp.GradScaler(device.type, enabled=amp)

    n_train = sum(np.load(d / "dec_action.npy", mmap_mode="r").shape[0] for d in dirs) * (1 - 1 / VAL_EVERY)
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
        print(f"resumed from {args.resume} at step {step} (epoch {start_epoch}), best nll {best:.4f}")

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "vocab.json").write_text(json.dumps(vocab))
    (out / "config.json").write_text(json.dumps({"d": args.d, "layers": args.layers, "vocab_sizes": sizes}))

    def save_last(epoch: int) -> None:
        torch.save({"model": model.state_dict(), "opt": opt.state_dict(), "sched": sched.state_dict(),
                    "scaler": scaler.state_dict(), "step": step, "best": best, "epoch": epoch}, out / "last.pt")

    t0, t_step0 = time.time(), step
    run_pl, run_vl, n_loss = torch.zeros((), device=device), torch.zeros((), device=device), 0
    for epoch in range(start_epoch, args.epochs):
        for batch in train_batches(dirs, vocab, args.batch_size, device, args.shards_in_memory):
            with torch.autocast(device.type, dtype=torch.float16, enabled=amp):
                logits, value = model(batch)
            logits = logits.float()
            legal = logits.gather(1, batch["action"][:, None]).squeeze(1) > NEG / 2
            p_loss = F.cross_entropy(logits[legal], batch["action"][legal])
            v_loss = F.binary_cross_entropy_with_logits(value.float(), batch["y"])
            loss = p_loss + args.value_weight * v_loss
            opt.zero_grad(set_to_none=True)
            scaler.scale(loss).backward()
            scaler.unscale_(opt)
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            scaler.step(opt)
            scaler.update()
            sched.step()
            step += 1
            run_pl += p_loss.detach()
            run_vl += v_loss.detach()
            n_loss += 1
            if step % args.eval_every == 0 or step == total:
                m = evaluate(model, val, device, amp)
                rate = (step - t_step0) * args.batch_size / (time.time() - t0)
                print(f"ep {epoch} step {step}/{total} train_nll {run_pl.item() / n_loss:.4f} "
                      f"train_value {run_vl.item() / n_loss:.4f} "
                      + " ".join(f"{k} {v:.4f}" for k, v in m.items()) + f" | {rate:.0f} samples/s", flush=True)
                run_pl.zero_()
                run_vl.zero_()
                n_loss = 0
                if m["nll"] < best:
                    best = m["nll"]
                    torch.save(model.state_dict(), out / "model.pt")
                save_last(epoch)
            if step >= total:
                break
        if step >= total:
            break
        save_last(epoch + 1)
    print(f"done, best val nll {best:.4f}")


if __name__ == "__main__":
    main()
