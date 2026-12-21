"""Live-play features, without a Showdown server.

The logs in tests/data were recorded from one player's side of random-bot
Gen 9 OU games on a local server (pokeml.check_live covers live games).
"""

from pathlib import Path

import numpy as np
import pytest

from pokeml.features import CATEGORIES, SPECIAL, Vocab, featurize_battle
from pokeml.live import LiveBattle, encode, snapshot
from pokeml.parse import ParseError, parse_log
from pokeml.teams import _is_test

LOGS = sorted((Path(__file__).parent / "data").glob("gen9ou_*.log"))


@pytest.fixture(params=LOGS, ids=[p.name for p in LOGS])
def log_lines(request) -> list[str]:
    return request.param.read_text().splitlines()


def vocab_from(log_lines: list[str]) -> dict[str, list[str]]:
    vocabs = {c: Vocab() for c in CATEGORIES}
    featurize_battle(parse_log("\n".join(log_lines)), vocabs)
    return {c: v.itos for c, v in vocabs.items()}


def test_fixtures_exist():
    assert len(LOGS) >= 2


def test_incremental_feed_matches_offline_parse(log_lines):
    """Feeding lines one by one gives, at each turn, the snapshot parse_log records."""
    offline = {s.turn: s for s in parse_log("\n".join(log_lines)).snapshots if s.kind == 0}
    lb = LiveBattle()
    seen = 0
    for line in log_lines:
        lb.feed(line)
        if line.startswith("|turn|"):
            turn = int(line.split("|")[2])
            assert snapshot(lb, turn) == offline[turn]
            seen += 1
    assert seen == len(offline) > 0
    assert lb.error is None


def test_encode_matches_training_features(log_lines):
    """Live arrays for p1 equal the dataset arrays, with ids from the training vocab."""
    battle = parse_log("\n".join(log_lines))
    vocabs = {c: Vocab() for c in CATEGORIES}
    train = featurize_battle(battle, vocabs)
    vocab = {c: v.itos for c, v in vocabs.items()}
    for t, snap in enumerate(battle.snapshots):
        x = encode(snap, vocab, me=0)
        np.testing.assert_array_equal(x["ints"][0], train["ints"][t])
        np.testing.assert_array_equal(x["mon_f"][0], train["mon_f"][t])
        np.testing.assert_array_equal(x["side_f"][0], train["side_f"][t])
        np.testing.assert_array_equal(x["field_f"][0], train["field_f"][t])


def test_encode_flips_to_the_bot_side(log_lines):
    snap = parse_log("\n".join(log_lines)).snapshots[-1]
    vocab = vocab_from(log_lines)
    p1, p2 = encode(snap, vocab, me=0), encode(snap, vocab, me=1)
    for k in ("ints", "mon_f", "side_f"):
        np.testing.assert_array_equal(p2[k][0, 0], p1[k][0, 1])
        np.testing.assert_array_equal(p2[k][0, 1], p1[k][0, 0])
    np.testing.assert_array_equal(p2["field_f"], p1["field_f"])


def test_unknown_tokens_become_unk(log_lines):
    snap = parse_log("\n".join(log_lines)).snapshots[-1]
    x = encode(snap, {c: list(SPECIAL) for c in CATEGORIES}, me=0)
    assert set(np.unique(x["ints"])) <= {0, 1, 2}  # PAD, UNK, NONE
    assert (x["ints"][0, :, :, 0] == 1).all()       # every species is unknown


def test_parse_error_is_kept_and_reported(log_lines):
    start = log_lines.index("|start")
    lb = LiveBattle()
    for line in log_lines[:start + 1]:
        lb.feed(line)
    lb.feed("|switch|p1a: Nobody|Missingno, L100|100/100")
    assert lb.error and "Missingno" in lb.error
    lb.feed(log_lines[start + 1])  # later lines are still logged but not parsed
    assert lb.log[-1] == log_lines[start + 1]
    with pytest.raises(ParseError):
        snapshot(lb, 1)


def test_no_snapshot_before_start():
    with pytest.raises(ParseError):
        snapshot(LiveBattle(), 0)


def test_team_split():
    assert _is_test("competitive", "competitive/team_1")
    names = [f"hl_05_26/team_{i:06d}" for i in range(2000)]
    held_out = sum(_is_test("hl_05_26", n) for n in names)
    assert 60 < held_out < 140                       # about 1 in 20
    assert [_is_test("hl_05_26", n) for n in names] == [_is_test("hl_05_26", n) for n in names]
