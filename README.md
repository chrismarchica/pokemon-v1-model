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
web/api/                 Django REST API: play the bot in a browser (step 4)
web/frontend/            SvelteKit page for it, served by Django
scripts/validate_teams.js  bulk team validation with the local Showdown server
scripts/export_names.js    item and ability display names for the website
scripts/export_builder.js  legal Pokémon, moves, items and natures for the team builder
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

`data/` is gitignored, except `data/teams/test.jsonl`. Either copy the already-built shards over (fastest):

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


## Website (step 4)

Play the bot in a browser. `web/api/` is Django REST: it loads a checkpoint, plays each visitor's battle on the
Showdown server and serves the page. `web/frontend/` is a SvelteKit single-page app, built to static files that
Django serves, so there is one server and one URL.

```
web/api/battles/arena.py    visitor-vs-bot battles on poke-env's event loop (no Django in it)
web/api/battles/views.py    the REST endpoints (list at the top of the file)
web/api/openapi.json        the API schema, generated; web/frontend/src/lib/api-types.ts is generated from it
web/frontend/src/routes/    the team picker (/) and the battle page (/battle/[id])
```

Install the extra Python packages once (`uv sync --extra cu132 --extra web` on the GPU box, `--extra cpu --extra web`
on the laptop) and Node packages with `cd web/frontend && npm ci`. Then, with the Showdown server running on 8000:

```bash
# play on your home network: build the page, then Django serves it and the API on port 8001
(cd web/frontend && npm run build)
DJANGO_ALLOWED_HOSTS=192.168.1.15,localhost uv run python web/api/manage.py runserver 0.0.0.0:8001
# open http://192.168.1.15:8001

# working on the page: Vite reloads on save and passes /api on to Django
uv run python web/api/manage.py runserver 8001     # terminal 1
cd web/frontend && npm run dev                      # terminal 2, open http://localhost:5173
```

Settings come from the environment (all listed in `web/api/config/settings.py`): `POKEML_CHECKPOINT`
(default `checkpoints/rl`), `SHOWDOWN_SERVER`, `BOT_DELAY`, `MAX_BATTLES` and so on. Battles live in the server's
memory, so run one process; a refresh brings you back to your battle, and an idle one is forfeited after 30 minutes.

When you change what the API returns, regenerate the schema and the page's types (a test fails until you do):

```bash
uv run python web/api/manage.py spectacular --format openapi-json --file web/api/openapi.json
cd web/frontend && npm run types && npm run check
```

`web/api/battles/names.json` (item and ability names) comes from `node scripts/export_names.js ~/pokemon-showdown`.

The team builder (`/build`) gets its data from `GET /api/dex` and `GET /api/dex/<species>`. Django generates that data once per process by running `scripts/export_builder.js` against `SHOWDOWN_DIR`, the same checkout that checks pasted teams. It only offers Pokémon, abilities, items and moves that gen9ou allows. Movepools include moves from past generations, so a few combinations can still fail, and `POST /api/teams/check` reports those with Showdown's own message. The team you build is saved in your browser.

Pokémon sprites are not in this repo. The visitor's browser loads them from Showdown's public sprite server (`play.pokemonshowdown.com/sprites`), the same files Showdown's own client uses. The art belongs to Nintendo / Game Freak. The API sends each Pokémon's sprite file name (`battles/dex.py`). If a sprite can't load, the page draws a badge in the Pokémon's type colours instead.

The battle page replays each turn's log one line at a time (`web/frontend/src/lib/scene.ts` and `playback.svelte.ts`), so attacks, damage, faints and switches animate in order. The speed buttons (1×, 2×, Skip) are saved in the browser.

### Deploy to Cloud Run

The `Dockerfile` puts Showdown (private, on localhost) and Django in one container, and `start.sh` runs both. The
image includes `checkpoints/rl` and `data/teams/test.jsonl`, which are both tracked in git, so Cloud Run can build
straight from GitHub (in the console: "Continuously deploy from a repository", with the settings in `deploy.sh`).
To deploy from a terminal instead, with the `gcloud` CLI and a project with billing enabled:

```bash
mkdir -p checkpoints/rl
scp -O '192.168.1.15:~/pokemon-v1-model/checkpoints/rl/{model.pt,config.json,vocab.json}' checkpoints/rl/   # new weights from the GPU box
gcloud auth login
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com --project MY_PROJECT
PROJECT=MY_PROJECT ./deploy.sh
```

It must stay at one instance and one worker, because battles live in memory. A deploy or restart ends any games in
progress. It scales to zero when nobody is visiting, so the first visit after a quiet spell is slow. For a custom
domain, set `ALLOWED_HOSTS=.run.app,example.com`.
