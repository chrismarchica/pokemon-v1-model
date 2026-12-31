# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

A Gen 9 OU Pokémon Showdown bot: a win predictor trained on replays, then an imitation policy, then PPO self-play, plus a website to play against it. `README.md` has the full runbook for each stage (GPU box setup, dataset builds, training, evaluation, website).

## Commands

Run Python from the repo root; `data/` and `checkpoints/` paths are relative to it, and mostly gitignored: git tracks `data/teams/test.jsonl` and checkpoints without their training state, because the website's image is built from GitHub.

```bash
uv sync --extra cpu --extra web       # laptop / WSL; use cu132 instead of cpu on the GPU box (they conflict)
uv run pytest                         # all tests
uv run pytest tests/test_rl.py -k gae # one file / one test
```

`uv sync` removes extras you leave out, so always name both. No Python linter or formatter is configured.

Web tests skip silently: all of them if Django isn't installed, some without `data/teams` or a built Showdown checkout, and the full-game ones unless a Showdown server answers on `localhost:8000`. Check the skip count before trusting a pass on `web/api` changes.

```bash
# Showdown server (separate checkout, ~/pokemon-showdown or $SHOWDOWN_DIR); needed for check_live, evaluate, rl and the website
node pokemon-showdown start --no-security 8000

# Website: Django on 8001, Vite on 5173 proxying /api to it
uv run python web/api/manage.py runserver 8001
cd web/frontend && npm run dev        # also: npm run build, npm run check (type check)

# After changing what the API returns (a test fails until openapi.json is regenerated)
uv run python web/api/manage.py spectacular --format openapi-json --file web/api/openapi.json
cd web/frontend && npm run types && npm run check
```

## Architecture

### One feature path for training and live play

`parse.BattleState` consumes Showdown protocol lines. Offline, `parse_log` runs it over replays; live, `live.LivePlayer` feeds it every line the bot receives. Both then go through `features.fill_snapshot`. Live features are deliberately *not* built from poke-env's battle objects, which follow different rules. After touching `parse.py`, `features.py` or `live.py`, run `pokeml.check_live` (needs the server) to compare live features and action labels with offline parsing.

- **Snapshots hold public information only.** The acting player's private knowledge is filled in separately: from `hindsight` (what the side revealed over the whole battle) in `policy_data.host_batch` for training, and from the real team in `bot.with_private` for live play. These two are counterparts and must stay consistent.
- **Side 0 is always "us"** in model input. Stored arrays are p1/p2; `dataset.to_device` and `live.encode` do the flip.
- **Action space (14)**, defined in `features.py`: 0-3 moves, 4-7 the same moves with Tera, 8-13 switch to *team-preview slot* j. `policy.action_mask` is an upper bound from the rules; live play and RL pass the server's exact mask as `batch["mask"]`.
- **Vocab ids**: 0/1/2 are PAD/UNK/NONE. UNK means not revealed yet (or unknown to the vocab), NONE means known to be absent. Each shard has its own vocab, remapped to a global one at load.
- Changing the feature layout or action space invalidates built shards and existing checkpoints.

### Models and checkpoints

`PolicyNet` subclasses `WinPredictor`, sharing its encoder and value head, so each stage starts from the previous one's weights: `checkpoints/winpred` -> `checkpoints/policy` -> `checkpoints/rl`. A policy folder is `model.pt` + `config.json` + `vocab.json`, loaded by `policy.load_policy`.

`rl.py` runs worker processes that play games on the Showdown server (CPU inference, batched across concurrent battles by `Batcher`) and a learner that runs PPO with a KL penalty toward the imitation policy. `RLPlayer` extends `bot.PolicyPlayer`, which extends `LivePlayer`.

Host RAM is the main constraint in data code: arrays stay int16/float16 on the host, and upcasting and side swaps happen on the device per batch.

### Website

- `battles/arena.py` has no Django imports. Each match is two Showdown connections, the bot and a `HumanPlayer`, so neither sees the other's hidden information.
- poke-env battle objects may only be touched on its background loop (`POKE_LOOP`); Django threads go through `Arena._call`.
- `HumanPlayer` must never wait for the visitor inside a poke-env handler, which holds the battle's lock. It records a numbered pending decision and returns; `Arena.act` sends the choice later. A stale decision number gives a 409.
- There is no database. Battles live in memory, so run a single process.
- `services.py` holds the one `Arena`; tests swap in a stub with `set_arena`.
- Team validation and builder data shell out to `node scripts/*.js` against the Showdown checkout, so legality always comes from Showdown.
- Production is one Cloud Run container (`Dockerfile`, `start.sh`, `deploy.sh`) running both Showdown and Django, limited to one instance. Pushing new `checkpoints/rl` weights updates the deployed bot if the service is connected to GitHub.
- Settings are environment variables, listed at the top of `web/api/config/settings.py`.

The frontend is a static SvelteKit SPA (Svelte 5 runes, no SSR) that polls the battle endpoint. Django serves `web/frontend/build`, so rebuild to see changes on port 8001. The arena doesn't render server state directly: `playback.svelte.ts` replays new log lines one at a time through `scene.ts`, then rebuilds the scene from server state once caught up.

Generated files, not to be edited by hand: `web/api/openapi.json`, `web/frontend/src/lib/api-types.ts`, `web/api/battles/names.json` (from `scripts/export_names.js`).
