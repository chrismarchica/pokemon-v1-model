"""Decision labels, policy data and PolicyNet, on shards built from the fixture logs."""

from pathlib import Path

import numpy as np
import pytest
import torch

from pokeml.build_dataset import is_built, write_shard
from pokeml.dataset import build_global_vocab
from pokeml.features import A_SWITCH, A_TERA, N_ACTIONS
from pokeml.model import WinPredictor
from pokeml.parse import parse_log
from pokeml.policy import NEG, PolicyNet, action_mask
from pokeml.policy_data import host_batch, load_decisions, to_device_policy

LOGS = sorted((Path(__file__).parent / "data").glob("gen9ou_*.log"))
CPU = torch.device("cpu")


@pytest.fixture(scope="module")
def shard(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("processed") / "shard_000"
    write_shard(out, [(p.stem, p.read_text(), 1500) for p in LOGS])
    assert is_built(out)
    return out


@pytest.fixture(scope="module")
def data(shard):
    vocab = build_global_vocab([shard], min_count=1)
    parts = [load_decisions([shard], vocab, split) for split in ("train", "val")]
    return vocab, parts


def all_batches(parts):
    for a in parts:
        if len(a["dec_action"]):
            yield a, to_device_policy(host_batch(a, np.arange(len(a["dec_action"]))), CPU)


def test_shard_has_decisions(shard):
    n_snap = np.load(shard / "winner.npy").shape[0]
    dec_snap = np.load(shard / "dec_snap.npy")
    action = np.load(shard / "dec_action.npy")
    expected = sum(len(parse_log(p.read_text()).decisions) for p in LOGS)
    assert 0.9 * expected <= len(action) <= expected      # a few can't be encoded
    assert dec_snap.max() < n_snap and dec_snap.min() >= 0
    assert ((action >= 0) & (action < N_ACTIONS)).all()
    assert np.load(shard / "hind.npy").shape == (len(LOGS), 2, 6, 6)


def test_splits_cover_every_decision(shard, data):
    _, (train, val) = data
    assert len(train["dec_action"]) + len(val["dec_action"]) == len(np.load(shard / "dec_action.npy"))


def test_every_label_is_legal_under_the_mask(data):
    _, parts = data
    n = 0
    for _, b in all_batches(parts):
        mask = action_mask(b)
        assert mask[torch.arange(len(mask)), b["action"]].all()
        n += len(mask)
    assert n > 100


def test_forced_switches_only_allow_switches(data):
    _, parts = data
    for _, b in all_batches(parts):
        forced = b["kind"] == 1
        assert forced.any()
        assert not action_mask(b)[forced][:, :A_SWITCH].any()
        assert (b["action"][forced] >= A_SWITCH).all()


def test_actor_is_side_zero_and_value_label(data):
    _, parts = data
    for a, b in all_batches(parts):
        side = torch.from_numpy(a["dec_side"].astype(np.int64))
        winner = torch.from_numpy(a["winner"][a["dec_row"]].astype(np.int64))
        idx = np.argsort(np.arange(len(side)))  # host_batch sorts indices; arange is already sorted
        assert torch.equal(b["y"], (winner[idx] == side[idx]).float())


def test_hindsight_shows_the_chosen_move(data):
    _, parts = data
    for _, b in all_batches(parts):
        moves = b["action"] < A_SWITCH
        active = b["mon_f"][:, 0, :, 2].argmax(-1)
        k = b["action"] % A_TERA
        tok = b["ints"][torch.arange(len(k)), 0, active, 4 + k]
        assert (tok[moves] > 0).all()


def test_policy_net_starts_from_win_model(data):
    vocab, parts = data
    sizes = {c: len(v) for c, v in vocab.items()}
    torch.manual_seed(0)
    wp = WinPredictor(sizes).eval()
    pol = PolicyNet(sizes).eval()
    missing, unexpected = pol.load_state_dict(wp.state_dict(), strict=False)
    assert not unexpected
    assert {k.split(".")[0] for k in missing} == {"move_head", "switch_head"}
    _, b = next(all_batches(parts))
    logits, value = pol(b)
    assert logits.shape == (len(value), N_ACTIONS)
    assert torch.allclose(value, wp(b), atol=1e-5)          # value head is the win model
    assert (logits[~action_mask(b)] == NEG).all()


def test_one_training_step_lowers_the_loss(data):
    vocab, parts = data
    torch.manual_seed(0)
    model = PolicyNet({c: len(v) for c, v in vocab.items()}, d=32, layers=1, dropout=0.0)
    opt = torch.optim.Adam(model.parameters(), lr=3e-3)
    _, b = next(all_batches(parts))
    losses = []
    for _ in range(80):
        logits, _ = model(b)
        loss = torch.nn.functional.cross_entropy(logits, b["action"])
        opt.zero_grad()
        loss.backward()
        opt.step()
        losses.append(loss.item())
    assert losses[-1] < 0.75 * losses[0]  # starts memorizing one batch of random-bot choices
