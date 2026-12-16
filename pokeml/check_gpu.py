"""Sanity-check the GPU setup without touching any data.

    uv run python -m pokeml.check_gpu
    uv run python -m pokeml.check_gpu --batch-size 4096   # find how big a batch fits

Checks the CUDA build, that this torch has kernels for your card, then runs a
few fp16 training steps of the real model on random inputs and reports speed
and peak memory.
"""

from __future__ import annotations

import argparse
import time

import torch
import torch.nn.functional as F

from .features import N_FIELDF, N_INT, N_MONF, N_SIDEF
from .model import WinPredictor

SIZES = {"species": 900, "item": 130, "ability": 210, "type": 22, "move": 620}  # ~ real vocab sizes


def random_batch(B: int, device: torch.device) -> dict[str, torch.Tensor]:
    hi = torch.tensor([SIZES[c] for c in ["species", "item", "ability", "type"]] + [SIZES["move"]] * 4)
    ints = (torch.rand(B, 2, 6, N_INT) * hi).long()
    return {
        "ints": ints.to(device),
        "mon_f": torch.rand(B, 2, 6, N_MONF, device=device),
        "side_f": torch.rand(B, 2, N_SIDEF, device=device),
        "field_f": torch.rand(B, N_FIELDF, device=device),
        "y": (torch.rand(B, device=device) < 0.5).float(),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch-size", type=int, default=2048)
    ap.add_argument("--steps", type=int, default=50)
    ap.add_argument("--d", type=int, default=128)
    ap.add_argument("--layers", type=int, default=4)
    args = ap.parse_args()

    print(f"torch {torch.__version__}  built for CUDA {torch.version.cuda}")
    if torch.version.cuda is None:
        raise SystemExit("This is a CPU-only torch build. Run: uv sync --extra cu132")
    if not torch.cuda.is_available():
        raise SystemExit("torch can't see a GPU. Check `nvidia-smi` works; the cu132 build needs "
                         "NVIDIA driver >= 580 (sudo ubuntu-drivers install, then reboot).")

    dev = torch.device("cuda")
    p = torch.cuda.get_device_properties(dev)
    arch = f"sm_{p.major}{p.minor}"
    print(f"GPU: {p.name}  {arch}  {p.total_memory / 2**30:.1f} GiB  driver CUDA "
          f"{torch._C._cuda_getDriverVersion() // 1000}.{torch._C._cuda_getDriverVersion() % 1000 // 10}")
    archs = torch.cuda.get_arch_list()
    print(f"kernels in this build: {' '.join(archs)}")
    if arch not in archs and not any(a.startswith("compute_") and int(a[8:]) <= p.major * 10 + p.minor
                                     for a in archs):
        raise SystemExit(f"This torch build has no kernels for {arch}. Switch the cu132 index in "
                         "pyproject.toml to cu126 and pin torch<2.15 (cu126 still covers older cards).")

    x = torch.randn(4096, 4096, device=dev, dtype=torch.float16)
    torch.cuda.synchronize()
    t = time.time()
    for _ in range(20):
        x @ x
    torch.cuda.synchronize()
    print(f"fp16 matmul: {20 * 2 * 4096**3 / (time.time() - t) / 1e12:.1f} TFLOPS")

    model = WinPredictor(SIZES, d=args.d, layers=args.layers).to(dev)
    opt = torch.optim.AdamW(model.parameters(), lr=1e-3, fused=True)
    scaler = torch.amp.GradScaler("cuda")
    batch = random_batch(args.batch_size, dev)
    torch.cuda.reset_peak_memory_stats()
    for i in range(args.steps + 5):
        if i == 5:  # skip warmup steps in the timing
            torch.cuda.synchronize()
            t = time.time()
        with torch.autocast("cuda", dtype=torch.float16):
            loss = F.binary_cross_entropy_with_logits(model(batch).float(), batch["y"])
        opt.zero_grad(set_to_none=True)
        scaler.scale(loss).backward()
        scaler.step(opt)
        scaler.update()
    torch.cuda.synchronize()
    dt = time.time() - t
    print(f"train step: {dt / args.steps * 1000:.1f} ms at batch {args.batch_size} "
          f"-> {args.steps * args.batch_size / dt:,.0f} samples/s (GPU only, no data loading), "
          f"peak {torch.cuda.max_memory_allocated() / 2**30:.2f} GiB, loss {loss.item():.3f}")
    print("OK: GPU is ready to train.")


if __name__ == "__main__":
    main()
