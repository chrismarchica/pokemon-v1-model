"""Reinforcement learning by self-play (PPO), starting from the imitation policy.

    uv run python -m pokeml.rl --init checkpoints/policy --out checkpoints/rl --workers 4
    uv run python -m pokeml.rl --resume checkpoints/rl/last.pt          # same other flags

Needs a Showdown server on localhost:8000 and data/teams (see README).

Each iteration, worker processes play --games-per-iter games on training teams,
sampling actions from the current policy. The opponent of each chunk of games is
the current policy itself (both sides learn), an older snapshot from the league
(the imitation policy is its first member), or poke-env's heuristic bot. Then the
learner runs PPO on those games:

  reward     +1 win, -1 loss, 0 tie, at the end of the game only
  advantage  GAE with the value head, P(win) mapped to [-1, 1]
  loss       clipped policy loss + value BCE - entropy bonus
             + beta * KL(policy || imitation policy), beta easing off over the run

Every --eval-every iterations, workers play greedy games on held-out teams against
the imitation policy and the heuristic bot. --out holds model.pt (latest weights),
config.json and vocab.json, so it loads like any policy (bot.py, evaluate.py), plus
league/ snapshots and last.pt for --resume.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import multiprocessing as mp
import os
import random
import shutil
import time
from collections import Counter
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from poke_env import AccountConfiguration
from poke_env.player import SimpleHeuristicsPlayer

from .bot import PolicyPlayer
from .policy import PolicyNet, load_policy
from .teams import TeamPool
from .train import pick_device

OBS_KEYS = ("ints", "mon_f", "side_f", "field_f", "kind", "mask")
SELF, HEURISTIC, IMITATION = "self", "heuristic", "imitation"


# ---------------------------------------------------------------- acting (workers)

class Batcher:
    """Runs a model on every decision that arrives within `wait` seconds as one batch.

    Many battles run at once in a worker's event loop; batching their forward passes
    makes CPU inference several times cheaper per decision.
    """

    def __init__(self, model: PolicyNet, wait: float = 0.002, max_batch: int = 256) -> None:
        self.model, self.wait, self.max_batch = model, wait, max_batch
        self.pending: list[tuple[dict, asyncio.Future]] = []
        self.timer: asyncio.TimerHandle | None = None

    async def __call__(self, x: dict[str, np.ndarray]) -> tuple[torch.Tensor, float]:
        loop = asyncio.get_running_loop()
        fut = loop.create_future()
        self.pending.append((x, fut))
        if len(self.pending) >= self.max_batch:
            self.flush()
        elif self.timer is None:
            self.timer = loop.call_later(self.wait, self.flush)
        return await fut

    def flush(self) -> None:
        if self.timer is not None:
            self.timer.cancel()
            self.timer = None
        items, self.pending = self.pending, []
        if not items:
            return
        batch = {k: torch.from_numpy(np.concatenate([x[k] for x, _ in items])) for k in OBS_KEYS}
        try:
            with torch.no_grad():
                logits, value = self.model(batch)
        except Exception as e:  # never leave a battle waiting forever
            for _, fut in items:
                if not fut.done():
                    fut.set_exception(e)
            return
        for i, (_, fut) in enumerate(items):
            if not fut.done():
                fut.set_result((logits[i].float(), float(value[i])))


class RLPlayer(PolicyPlayer):
    """PolicyPlayer that asks a shared Batcher, samples (or plays greedily) and can record its games."""

    def __init__(self, *args, batcher: Batcher, record: bool, sample: bool, **kwargs) -> None:
        super().__init__(*args, model=batcher.model, **kwargs)
        self.batcher, self.record, self.sample = batcher, record, sample
        self.steps: dict[str, list] = {}
        self.done: list[tuple[list, float]] = []  # (steps, reward) per finished recorded game

    async def choose_move(self, battle):
        obs = self.observe(battle)
        if obs is None:
            self.fallbacks += 1
            return self.choose_random_move(battle)
        x, plan = obs
        logits, value = await self.batcher(x)
        if self.sample:
            a = int(torch.multinomial(torch.softmax(logits, -1), 1))
        else:
            a = int(logits.argmax())
        if self.record:
            logp = float(torch.log_softmax(logits, -1)[a])
            self.steps.setdefault(battle.battle_tag, []).append((x, a, logp, value))
        return self.order(battle, a, plan)

    def _battle_finished_callback(self, battle) -> None:
        steps = self.steps.pop(battle.battle_tag, None)
        if self.record and steps:
            self.done.append((steps, 1.0 if battle.won else -1.0 if battle.lost else 0.0))
        super()._battle_finished_callback(battle)


def gae(value_logits: np.ndarray, reward: float, lam: float) -> tuple[np.ndarray, np.ndarray]:
    """Advantages and value targets (in [-1, 1]) for one game; gamma = 1, reward at the end."""
    v = 2 / (1 + np.exp(-value_logits.astype(np.float64))) - 1
    nxt = np.append(v[1:], 0.0)
    delta = nxt - v
    delta[-1] += reward
    adv = np.zeros_like(v)
    run = 0.0
    for t in range(len(v) - 1, -1, -1):
        run = delta[t] + lam * run
        adv[t] = run
    return adv.astype(np.float32), (adv + v).astype(np.float32)


def pack(games: list[tuple[list, float]], lam: float) -> dict[str, np.ndarray]:
    """Stack recorded games into training arrays."""
    cols: dict[str, list] = {k: [] for k in OBS_KEYS + ("action", "logp", "adv", "ret")}
    for steps, reward in games:
        adv, ret = gae(np.array([s[3] for s in steps]), reward, lam)
        for k in OBS_KEYS:
            cols[k].append(np.concatenate([s[0][k] for s in steps]))
        cols["action"].append(np.array([s[1] for s in steps], np.int64))
        cols["logp"].append(np.array([s[2] for s in steps], np.float32))
        cols["adv"].append(adv)
        cols["ret"].append(ret)
    if not games:
        return {}
    out = {k: np.concatenate(v) for k, v in cols.items()}
    out["ints"] = out["ints"].astype(np.int16)  # 4x smaller to send; ids are < 32768
    return out


async def _worker(wid: int, init: str, concurrency: int, tasks, results) -> None:
    model_dir = Path(init)
    cfg = json.loads((model_dir / "config.json").read_text())
    vocab = json.loads((model_dir / "vocab.json").read_text())

    def new_model() -> PolicyNet:
        return PolicyNet(cfg["vocab_sizes"], d=cfg["d"], layers=cfg["layers"]).eval()

    batchers = {"cur": Batcher(new_model()), "opp": Batcher(new_model())}
    loaded: dict[str, str | None] = {"cur": None, "opp": None}
    players: dict[tuple, object] = {}
    common = dict(battle_format="gen9ou", max_concurrent_battles=concurrency)

    def load(slot: str, path: str, version: str) -> None:
        if loaded[slot] != version:
            batchers[slot].model.load_state_dict(torch.load(path, map_location="cpu"))
            loaded[slot] = version

    def player(key: tuple, make):
        if key not in players:
            name = f"rl{os.getpid() % 10000}w{wid}n{len(players)}"
            players[key] = make(AccountConfiguration(name, None))
        return players[key]

    while True:
        task = await asyncio.to_thread(tasks.get)
        if task is None:
            break
        load("cur", task["weights"], task["version"])
        split, greedy, opp_name = task["split"], task["greedy"], task["opponent"]
        me = player(("me", split, greedy), lambda acc: RLPlayer(
            account_configuration=acc, batcher=batchers["cur"], vocab=vocab, record=not greedy,
            sample=not greedy, team=TeamPool(split, seed=hash((wid, split, 0)) % 2**31), **common))
        if opp_name == SELF:
            opp = player(("self", split), lambda acc: RLPlayer(
                account_configuration=acc, batcher=batchers["cur"], vocab=vocab, record=True, sample=True,
                team=TeamPool(split, seed=hash((wid, split, 1)) % 2**31), **common))
        elif opp_name == HEURISTIC:
            opp = player(("heuristic", split), lambda acc: SimpleHeuristicsPlayer(
                account_configuration=acc, team=TeamPool(split, seed=hash((wid, split, 2)) % 2**31), **common))
        else:
            load("opp", task["opponent_weights"], task["opponent_weights"])
            opp = player(("opp", split, greedy), lambda acc: RLPlayer(
                account_configuration=acc, batcher=batchers["opp"], vocab=vocab, record=False,
                sample=not greedy, team=TeamPool(split, seed=hash((wid, split, 3)) % 2**31), **common))
        w0, n0, f0, t0 = me.n_won_battles, me.n_finished_battles, me.fallbacks, time.time()
        me.fallback_reasons.clear()
        await me.battle_against(opp, n_battles=task["games"])
        games = me.done + (opp.done if opp_name == SELF else [])
        me.done.clear()
        if opp_name == SELF:
            opp.done.clear()
        result = {"task": task, "wins": me.n_won_battles - w0, "games": me.n_finished_battles - n0,
                  "fallbacks": me.fallbacks - f0, "fallback_reasons": dict(me.fallback_reasons), "seconds": time.time() - t0,
                  "data": pack(games, task["lam"]) if games else {}}
        for p in (me, opp):  # poke-env keeps every battle otherwise: GBs over a long run
            try:
                p.reset_battles()
            except EnvironmentError:  # a battle still closing; it goes next time
                pass
        results.put(result)


def worker_main(wid: int, init: str, concurrency: int, tasks, results) -> None:
    torch.set_num_threads(1)
    asyncio.run(_worker(wid, init, concurrency, tasks, results))


# ---------------------------------------------------------------- learning

def to_device(data: dict[str, np.ndarray], idx: np.ndarray, device: torch.device) -> dict[str, torch.Tensor]:
    b = {k: torch.from_numpy(data[k][idx]).to(device, non_blocking=True) for k in data}
    b["ints"] = b["ints"].long()
    return b


@torch.no_grad()
def ref_logp(ref: PolicyNet, data: dict, device: torch.device, batch_size: int = 4096) -> np.ndarray:
    out = []
    for s in range(0, len(data["action"]), batch_size):
        b = to_device(data, np.arange(s, min(s + batch_size, len(data["action"]))), device)
        out.append(torch.log_softmax(ref(b)[0].float(), -1).cpu())
    return torch.cat(out).numpy()


def ppo_update(model: PolicyNet, opt, data: dict[str, np.ndarray], device: torch.device, *, beta: float,
               epochs: int = 3, minibatch: int = 1024, clip: float = 0.2, ent_coef: float = 0.005,
               value_weight: float = 0.5, max_grad_norm: float = 1.0) -> dict[str, float]:
    """PPO on one iteration's games; data needs ref_logp [N, 14] (the imitation policy's log-probs)."""
    model.eval()  # no dropout, so the ratio compares the same function the workers ran
    n = len(data["action"])
    stats: dict[str, float] = {"pg": 0, "value": 0, "entropy": 0, "kl_ref": 0, "approx_kl": 0, "clipfrac": 0}
    steps = 0
    for _ in range(epochs):
        perm = np.random.permutation(n)
        for s in range(0, n, minibatch):
            idx = perm[s:s + minibatch]
            if len(idx) < 2:
                continue
            b = to_device(data, idx, device)
            logits, v = model(b)
            logp_all = torch.log_softmax(logits.float(), -1)
            logp = logp_all.gather(1, b["action"][:, None]).squeeze(1)
            ratio = torch.exp(logp - b["logp"])
            adv = (b["adv"] - b["adv"].mean()) / (b["adv"].std() + 1e-8)
            pg = -torch.min(ratio * adv, ratio.clamp(1 - clip, 1 + clip) * adv).mean()
            p = logp_all.exp()
            entropy = -(p * logp_all).sum(-1).mean()
            kl_ref = (p * (logp_all - b["ref_logp"])).sum(-1).mean()
            v_loss = F.binary_cross_entropy_with_logits(v.float(), (b["ret"] + 1) / 2)
            loss = pg + value_weight * v_loss - ent_coef * entropy + beta * kl_ref
            opt.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), max_grad_norm)
            opt.step()
            with torch.no_grad():
                stats["pg"] += pg.item()
                stats["value"] += v_loss.item()
                stats["entropy"] += entropy.item()
                stats["kl_ref"] += kl_ref.item()
                stats["approx_kl"] += (b["logp"] - logp).mean().item()
                stats["clipfrac"] += ((ratio - 1).abs() > clip).float().mean().item()
            steps += 1
    return {k: v / max(steps, 1) for k, v in stats.items()}


def beta_at(it: int, args) -> float:
    """KL weight towards the imitation policy: linear from --kl-start to --kl-end over --kl-decay iters."""
    f = min(it / max(args.kl_decay, 1), 1.0)
    return args.kl_start + f * (args.kl_end - args.kl_start)


def save_atomic(obj, path: Path) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    torch.save(obj, tmp)
    os.replace(tmp, path)


def run_tasks(tasks_q, results_q, specs: list[dict]) -> list[dict]:
    for t in specs:
        tasks_q.put(t)
    return [results_q.get() for _ in specs]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--init", type=Path, default=Path("checkpoints/policy"), help="imitation policy folder")
    ap.add_argument("--out", type=Path, default=Path("checkpoints/rl"))
    ap.add_argument("--resume", type=Path, default=None, help="last.pt from an earlier run")
    ap.add_argument("--iters", type=int, default=500)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--concurrency", type=int, default=16, help="battles at once per worker")
    ap.add_argument("--games-per-iter", type=int, default=384)
    ap.add_argument("--chunk", type=int, default=16, help="games per task (one opponent per task)")
    ap.add_argument("--self-frac", type=float, default=0.5, help="share of games against itself")
    ap.add_argument("--heuristic-frac", type=float, default=0.1, help="share against the heuristic bot")
    ap.add_argument("--snapshot-every", type=int, default=10, help="iterations between league snapshots")
    ap.add_argument("--league-size", type=int, default=20, help="most recent snapshots kept as opponents")
    ap.add_argument("--lr", type=float, default=1e-4)
    ap.add_argument("--ppo-epochs", type=int, default=3)
    ap.add_argument("--minibatch", type=int, default=1024)
    ap.add_argument("--clip", type=float, default=0.2)
    ap.add_argument("--ent-coef", type=float, default=0.005)
    ap.add_argument("--value-weight", type=float, default=0.5)
    ap.add_argument("--lam", type=float, default=0.95)
    ap.add_argument("--kl-start", type=float, default=0.1)
    ap.add_argument("--kl-end", type=float, default=0.01)
    ap.add_argument("--kl-decay", type=int, default=300, help="iterations to ease the KL weight")
    ap.add_argument("--eval-every", type=int, default=10)
    ap.add_argument("--eval-games", type=int, default=200, help="per opponent, on held-out teams")
    ap.add_argument("--device", default="auto")
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()

    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)
    device = pick_device(args.device)
    out = args.out
    (out / "league").mkdir(parents=True, exist_ok=True)

    model, _ = load_policy(args.init, device)
    ref, _ = load_policy(args.init, device)
    for p in ref.parameters():
        p.requires_grad_(False)
    for f in ("config.json", "vocab.json"):
        shutil.copy(args.init / f, out / f)
    imitation_path = out / "league" / "imitation.pt"
    if not imitation_path.exists():
        torch.save(ref.state_dict(), imitation_path)
    opt = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=0.0)

    start, league, history = 0, [str(imitation_path)], []
    if args.resume:
        ck = torch.load(args.resume, map_location=device)
        model.load_state_dict(ck["model"])
        opt.load_state_dict(ck["opt"])
        start, league, history = ck["iter"], ck["league"], ck.get("history", [])
        print(f"resumed from {args.resume} at iteration {start}, league of {len(league)}")

    ctx = mp.get_context("spawn")
    tasks_q, results_q = ctx.Queue(), ctx.Queue()
    procs = [ctx.Process(target=worker_main, args=(w, str(args.init), args.concurrency, tasks_q, results_q),
                         daemon=True) for w in range(args.workers)]
    for p in procs:
        p.start()
    weights = out / "current.pt"
    version = [0]

    def publish() -> dict:
        """Write the current weights for the workers; tasks carry a version so workers reload."""
        save_atomic({k: v.cpu() for k, v in model.state_dict().items()}, weights)
        version[0] += 1
        return {"weights": str(weights), "version": f"{os.getpid()}-{version[0]}"}

    def evaluate(it: int) -> dict[str, float]:
        cur = publish()
        specs = []
        for opp in (IMITATION, HEURISTIC):
            for g in range(0, args.eval_games, args.chunk):
                specs.append({**cur, "split": "test", "greedy": True, "opponent": opp,
                              "opponent_weights": str(imitation_path), "games": min(args.chunk, args.eval_games - g),
                              "lam": args.lam})
        res = run_tasks(tasks_q, results_q, specs)
        rates = {}
        for opp in (IMITATION, HEURISTIC):
            w = sum(r["wins"] for r in res if r["task"]["opponent"] == opp)
            n = sum(r["games"] for r in res if r["task"]["opponent"] == opp)
            rates[f"vs_{opp}"] = w / max(n, 1)
        print(f"eval iter {it}: greedy on test teams, {args.eval_games} games each: "
              + " ".join(f"{k} {v:.1%}" for k, v in rates.items()), flush=True)
        return rates

    try:
        if start == 0:
            history.append({"iter": 0, **evaluate(0)})
        for it in range(start + 1, args.iters + 1):
            t0 = time.time()
            cur = publish()
            specs = []
            for _ in range(max(1, args.games_per_iter // args.chunk)):
                r = random.random()
                if r < args.self_frac:
                    opp, opp_w = SELF, ""
                elif r < args.self_frac + args.heuristic_frac:
                    opp, opp_w = HEURISTIC, ""
                else:
                    opp_w = random.choice(league)
                    opp = "league"
                specs.append({**cur, "split": "train", "greedy": False, "opponent": opp,
                              "opponent_weights": opp_w, "games": args.chunk, "lam": args.lam})
            res = run_tasks(tasks_q, results_q, specs)
            t_play = time.time() - t0
            parts = [r["data"] for r in res if r["data"]]
            if not parts:
                print(f"iter {it}: no decisions recorded, skipping", flush=True)
                continue
            data = {k: np.concatenate([p[k] for p in parts]) for k in parts[0]}
            data["ref_logp"] = ref_logp(ref, data, device)
            beta = beta_at(it, args)
            stats = ppo_update(model, opt, data, device, beta=beta, epochs=args.ppo_epochs,
                               minibatch=args.minibatch, clip=args.clip, ent_coef=args.ent_coef,
                               value_weight=args.value_weight)
            n_games = sum(r["games"] for r in res)
            by: dict[str, list[int]] = {}
            for r in res:
                k = r["task"]["opponent"]
                by.setdefault(k, [0, 0])
                by[k][0] += r["wins"]
                by[k][1] += r["games"]
            wins = " ".join(f"{k} {w}/{n}" for k, (w, n) in sorted(by.items()))
            print(f"iter {it} games {n_games} decisions {len(data['action'])} | {n_games / t_play:.1f} games/s "
                  f"play {t_play:.0f}s learn {time.time() - t0 - t_play:.0f}s | wins {wins} | beta {beta:.3f} "
                  + " ".join(f"{k} {v:.4f}" for k, v in stats.items())
                  + f" | fallbacks {sum(r['fallbacks'] for r in res)}", flush=True)
            why = Counter()
            for r in res:  # Struggle and recharge turns have only one option: nothing to report
                why.update({k: n for k, n in r["fallback_reasons"].items()
                            if k not in ("no legal action: struggle", "no legal action: recharge")})
            if why:
                print("  fallbacks: " + "; ".join(f"{n}x {k}" for k, n in why.most_common(3)), flush=True)
            if it % args.snapshot_every == 0:
                snap = out / "league" / f"iter_{it:05d}.pt"
                torch.save({k: v.cpu() for k, v in model.state_dict().items()}, snap)
                league = [league[0]] + (league[1:] + [str(snap)])[-args.league_size:]
            if it % args.eval_every == 0 or it == args.iters:
                history.append({"iter": it, **evaluate(it)})
                save_atomic({k: v.cpu() for k, v in model.state_dict().items()}, out / "model.pt")
                (out / "history.json").write_text(json.dumps(history, indent=1))
            save_atomic({"model": model.state_dict(), "opt": opt.state_dict(), "iter": it, "league": league,
                         "history": history}, out / "last.pt")
    finally:
        for _ in procs:
            tasks_q.put(None)
        for p in procs:
            p.join(timeout=30)
            if p.is_alive():
                p.terminate()
    print("done")


if __name__ == "__main__":
    main()
