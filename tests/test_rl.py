"""Self-play pieces that don't need a Showdown server: GAE, batched acting, PPO steps."""

import asyncio
from pathlib import Path

import numpy as np
import pytest
import torch

from pokeml.features import CATEGORIES, Vocab, featurize_battle
from pokeml.live import encode
from pokeml.parse import parse_log
from pokeml.policy import PolicyNet, action_mask
from pokeml.rl import OBS_KEYS, Batcher, gae, pack, ppo_update

LOGS = sorted((Path(__file__).parent / "data").glob("gen9ou_*.log"))


@pytest.fixture(scope="module")
def obs():
    """Per-snapshot model inputs (batch axis 1) from the fixture logs, with the rules' mask."""
    battles = [parse_log(p.read_text()) for p in LOGS]
    vocabs = {c: Vocab() for c in CATEGORIES}
    for b in battles:
        featurize_battle(b, vocabs)
    vocab = {c: v.itos for c, v in vocabs.items()}
    out = []
    for b in battles:
        for snap in b.snapshots:
            for me in (0, 1):
                x = encode(snap, vocab, me)
                x["kind"] = np.array([snap.kind], np.int64)
                x["mask"] = action_mask({k: torch.from_numpy(v) for k, v in x.items()}).numpy()
                if x["mask"].any():
                    out.append(x)
    torch.manual_seed(0)
    model = PolicyNet({c: len(v) for c, v in vocab.items()}, d=32, layers=1).eval()
    return model, out


def test_gae_sums_to_the_outcome():
    logits = np.array([0.0, 0.5, -0.3, 1.2])
    adv, ret = gae(logits, 1.0, lam=1.0)
    v = 2 / (1 + np.exp(-logits)) - 1
    np.testing.assert_allclose(ret, 1.0, atol=1e-6)      # lambda 1: every target is the final reward
    np.testing.assert_allclose(adv, 1.0 - v, atol=1e-6)
    adv0, ret0 = gae(logits, -1.0, lam=0.0)              # lambda 0: one-step targets
    np.testing.assert_allclose(ret0[:-1], v[1:], atol=1e-6)
    assert abs(ret0[-1] + 1.0) < 1e-6


def test_batched_acting_matches_one_at_a_time(obs):
    model, xs = obs
    xs = xs[:40]

    async def run():
        batcher = Batcher(model, wait=0.01)
        return await asyncio.gather(*(batcher(x) for x in xs))

    batched = asyncio.run(run())
    for x, (logits, value) in zip(xs, batched):
        with torch.no_grad():
            l1, v1 = model({k: torch.from_numpy(v) for k, v in x.items()})
        torch.testing.assert_close(logits, l1[0].float(), atol=1e-4, rtol=1e-4)
        assert abs(value - float(v1[0])) < 1e-4


def test_pack_stacks_games(obs):
    model, xs = obs
    games = [([(x, 0, -1.0, 0.0) for x in xs[:5]], 1.0), ([(x, 1, -2.0, 0.0) for x in xs[5:8]], -1.0)]
    d = pack(games, 0.95)
    assert all(len(d[k]) == 8 for k in OBS_KEYS + ("action", "logp", "adv", "ret"))
    assert d["ints"].dtype == np.int16
    assert (d["ret"][:5] > 0).all() and (d["ret"][5:] < 0).all()


def test_ppo_raises_the_probability_of_good_actions(obs):
    model, xs = obs
    model = PolicyNet({k: m.num_embeddings for k, m in
                       [("species", model.mon.species), ("item", model.mon.item), ("ability", model.mon.ability),
                        ("type", model.mon.tera), ("move", model.mon.move)]}, d=32, layers=1)
    model.load_state_dict(obs[0].state_dict())
    rng = np.random.default_rng(0)
    batch = {k: np.concatenate([x[k] for x in xs]) for k in OBS_KEYS}
    t = {k: torch.from_numpy(v) for k, v in batch.items()}
    with torch.no_grad():
        logp_all = torch.log_softmax(model(t)[0], -1).numpy()
    legal = batch["mask"]
    action = np.array([rng.choice(np.flatnonzero(m)) for m in legal])
    good = rng.random(len(action)) < 0.5                     # half the choices won, half lost
    data = {**batch, "action": action, "logp": logp_all[np.arange(len(action)), action].astype(np.float32),
            "adv": np.where(good, 1.0, -1.0).astype(np.float32), "ret": np.where(good, 1.0, -1.0).astype(np.float32),
            "ref_logp": logp_all.astype(np.float32)}
    data["ints"] = data["ints"].astype(np.int16)
    opt = torch.optim.Adam(model.parameters(), lr=1e-3)
    before = data["logp"].copy()
    for _ in range(5):
        stats = ppo_update(model, opt, data, torch.device("cpu"), beta=0.0, epochs=1, minibatch=64)
    with torch.no_grad():
        after = torch.log_softmax(model(t)[0], -1).numpy()[np.arange(len(action)), action]
    d = after - before  # PPO clipping caps one batch at a ratio of 1.2 (log 0.18)
    assert d[good].mean() > 0.02 and d[~good].mean() < -0.02, (d[good].mean(), d[~good].mean())
    assert np.isfinite(list(stats.values())).all()
