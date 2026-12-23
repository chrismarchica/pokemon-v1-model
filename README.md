# pokeml: Pokémon Showdown win predictor

Predicts P(player wins) from any turn of a Gen 9 OU battle. Data: Showdown replays from
`jakegrigsby/metamon-raw-replays` on Hugging Face (shards 0–34 are gen9ou, about 57k battles and 1.38M
turn snapshots each). Model: a small transformer over [CLS, field, 6 + 6 mons].

```
pokeml/parse.py          replay log -> per-turn public-state snapshots
pokeml/features.py       snapshots -> fixed-size int16/fp16 arrays
pokeml/build_dataset.py  download parquet shards -> data/processed/shard_XXX/
pokeml/dataset.py        unify vocabs, shuffle, stream batches to the GPU
pokeml/model.py          WinPredictor
pokeml/train.py          training loop (CUDA + fp16 AMP, resumable)
pokeml/check_gpu.py      GPU sanity check, no data needed
pokeml/teams.py          legal Gen 9 OU team pools for live battles (data/teams/)
pokeml/live.py           live-battle features from a Showdown server, same code path as parse.py
pokeml/check_live.py     random-bot games that check live features and action labels against offline parsing
pokeml/policy.py         PolicyNet: WinPredictor + action heads (4 moves, 4 Tera moves, 6 switches)
pokeml/policy_data.py    decision batches: the actor's side filled in from hindsight
pokeml/train_policy.py   imitation learning on human choices, starting from the win model
pokeml/bot.py            PolicyPlayer: plays live with a trained policy
pokeml/evaluate.py       policy vs poke-env's random / max-power / heuristic bots, or another policy (--baseline)
pokeml/rl.py             self-play reinforcement learning (PPO) starting from the imitation policy
scripts/validate_teams.js  bulk team validation with the local Showdown server
```

## GPU box setup (Ubuntu + RTX 2060)

```bash
# 1. NVIDIA driver (the cu132 torch build needs driver >= 580)
sudo ubuntu-drivers install && sudo reboot
nvidia-smi                               # should list the RTX 2060

# 2. uv + project (uv fetches Python 3.14 itself)
curl -LsSf https://astral.sh/uv/install.sh | sh
cd pokemon && uv sync --extra cu132      # on the WSL laptop: uv sync --extra cpu

# 3. Check the GPU before touching data
uv run python -m pokeml.check_gpu
```

You don't need the CUDA toolkit; the torch wheel ships its own CUDA runtime. Only the driver matters.

## Data

`data/` is gitignored. Either copy the already-built shards over (fastest):

```bash
rsync -avP data/processed/ gamingpc:~/pokemon/data/processed/   # ~1.8 GB, shards 0-1
rsync -avP data/raw/data/  gamingpc:~/pokemon/data/raw/data/     # optional, 8 raw parquets, skips re-download
```

or build on the GPU box. **Watch RAM**: each worker peaks at about 2.5 GB, and one built shard is about 0.95 GB on disk
(about 33 GB for all 35).

```bash
uv run python -m pokeml.build_dataset --shards 2-7 --workers 2    # ~ free RAM in GB / 3 workers
```

## Train

```bash
uv run python -m pokeml.train --shards 0 1 --max-steps 2000 --eval-every 500     # quick first run
uv run python -m pokeml.train --batch-size 2048 --lr 2e-3 --epochs 2            # all built shards
uv run python -m pokeml.train --batch-size 2048 --lr 2e-3 --epochs 2 --resume checkpoints/winpred/last.pt
```

Host RAM is about (`--shards-in-memory` + 1) GB (default 2 shards, so about 3 GB). GPU memory is tiny for this model;
`check_gpu --batch-size N` shows peak use. If the GPU sits idle waiting on data, raise `--batch-size`.
Checkpoints: `model.pt` is the best val logloss and `last.pt` is the full state for `--resume`.

## Live battles (local Showdown server)

Needs Node.js. The server lives outside the repo, in `~/pokemon-showdown` (or set `SHOWDOWN_DIR`).

```bash
git clone --depth 1 https://github.com/smogon/pokemon-showdown.git ~/pokemon-showdown
cd ~/pokemon-showdown && npm install && cp config/config-example.js config/config.js
node pokemon-showdown start --no-security 8000     # keep running, e.g. in its own tmux window
```

Then, from the repo:

```bash
uv run python -m pokeml.teams                       # download + validate teams -> data/teams/{train,test}.jsonl
uv run python -m pokeml.check_live --games 250      # random bots; prints OK or the failed checks
```

Teams come from `jakegrigsby/metamon-teams`: the expert sample teams are all held out for testing, as is 1 in 20
of the high-ladder teams. Run several `check_live` processes at once with different `--name` values to use more cores.

## Tests

```bash
uv run pytest            # no server needed
```

## Imitation learning (step 2)

Shards now also record each player's choices (`dec_*.npy`) and what each side revealed about its own team
(`hind.npy`). Shards built before this are rebuilt in place by `build_dataset` (the old files are replaced once the
new shard is complete). A shard is now about 1.3 GB (about 45 GB for all 35), since mid-turn switches get their own
snapshot; the win model trains on those too.

```bash
uv run python -m pokeml.build_dataset --shards 0-34 --workers 3
uv run python -m pokeml.train_policy --init checkpoints/winpred --batch-size 2048 --lr 1e-3 --shards-in-memory 3
uv run python -m pokeml.evaluate --policy checkpoints/policy --games 200     # needs the Showdown server
```

`train_policy` prints `acc` (how often its top action is the human's), `random_acc` (a random legal action, for
scale), accuracy for moves, Tera moves, voluntary switches and forced switches, and the value head's logloss.

## Self-play (step 3)

`rl.py` improves the imitation policy by playing. Worker processes play games on training teams with the current
policy (sampling its actions) against itself, older snapshots of itself (the league, which starts with the imitation
policy) or the heuristic bot. After each round of games, the learner runs PPO on them: reward +1 for a win and -1
for a loss, at the end of the game. A penalty keeps the policy near the imitation policy and eases off over the run.
Needs the Showdown server and `data/teams`.

```bash
uv run python -m pokeml.rl --init checkpoints/policy --out checkpoints/rl --workers 4
uv run python -m pokeml.rl --init checkpoints/policy --out checkpoints/rl --workers 4 --resume checkpoints/rl/last.pt
uv run python -m pokeml.evaluate --policy checkpoints/rl --baseline checkpoints/policy --games 1000
```

Each iteration prints games/s, wins by opponent type and the PPO statistics. `approx_kl` and `clipfrac` show how far
one update moved the policy (around 0.002-0.02 and a few percent are healthy), and `kl_ref` shows how far it has moved
from the imitation policy. Every `--eval-every` iterations it plays greedy games on held-out teams against the
imitation policy and the heuristic bot, and writes `model.pt` and `history.json`. Step 3 is done when, over 1,000
games on held-out teams, it clearly beats both.

