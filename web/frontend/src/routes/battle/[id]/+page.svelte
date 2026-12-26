<script lang="ts">
	import { untrack } from 'svelte';
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { ApiError, api, current } from '#lib/api.ts';
	import type { BattleState, Choice, OwnMon } from '#lib/types.ts';
	import { typeColor } from '#lib/pokemon.ts';
	import { Playback, type Speed } from '#lib/playback.svelte.ts';
	import Arena from '#lib/components/Arena.svelte';
	import BattleLog from '#lib/components/BattleLog.svelte';
	import Sprite from '#lib/components/Sprite.svelte';
	import TypeBadge from '#lib/components/TypeBadge.svelte';

	const id = $derived(page.params.id!);
	let st = $state<BattleState | null>(null);
	let pb = $state(new Playback());
	let tera = $state(false);
	let sending = $state(false);
	let error = $state('');
	let gone = $state(false);

	const me = $derived(st?.team[0]?.id.slice(0, 2) ?? 'p1');
	const opts = $derived(st?.status === 'your_turn' && !pb.busy ? st.options : null);
	const byId = $derived(new Map((st?.team ?? []).map((m) => [m.id, m])));
	const active = $derived(st?.team.find((m) => m.active));
	const over = $derived(st?.status === 'finished' || st?.status === 'error');
	const done = $derived(over && !pb.busy); // the result shows once the last turn has played
	const preview = $derived(
		st && pb.scene.turn === 0 && !pb.scene.me.active && !pb.scene.them.active
			? { mine: st.team, theirs: st.opponent }
			: null
	);

	const caption = $derived.by(() => {
		if (!st) return '';
		if (pb.busy) return pb.caption;
		if (st.status === 'finished') return st.result === 'won' ? 'You won the battle!' : st.result === 'lost' ? 'The bot won the battle.' : 'The battle ended in a tie.';
		if (st.status === 'error') return 'Something went wrong.';
		if (st.status === 'waiting') return 'Waiting for the bot…';
		if (st.kind === 'teampreview') return 'Choose the Pokémon to lead with.';
		if (st.options?.force_switch) return 'Choose a Pokémon to send in.';
		return pb.scene.me.active ? `What will ${pb.scene.me.active.name} do?` : '';
	});

	const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

	/** Poll the battle until it ends; returns a function that stops polling. */
	function poll(battleId: string): () => void {
		let stopped = false;
		let since = 0; // log lines already fetched
		const player = new Playback();
		pb = player;
		st = null;
		gone = false;
		(async () => {
			let first = true;
			while (!stopped) {
				try {
					const s = await api.state(battleId, since);
					if (stopped) return;
					since = s.log_next;
					if (first && s.status !== 'starting') {
						player.start(s); // a fresh page or a resume: show the battle as it is now
						first = false;
					} else if (!first) player.push(s);
					st = s;
					error = '';
					if (s.status === 'finished' || s.status === 'error') {
						current.clear();
						return;
					}
				} catch (e) {
					if (e instanceof ApiError && e.status === 404) {
						gone = true;
						current.clear();
						return;
					}
					error = e instanceof Error ? e.message : String(e);
				}
				// nothing changes until you choose, so poll gently on your turn
				await sleep(st?.status === 'your_turn' ? 1500 : 400);
			}
		})();
		return () => {
			stopped = true;
			player.stop();
		};
	}

	$effect(() => {
		const battleId = id; // rerun only when the id changes
		return untrack(() => poll(battleId));
	});

	async function send(choice: Choice) {
		if (!st?.decision) return;
		sending = true;
		error = '';
		try {
			const s = await api.act(id, st.decision, choice);
			st = { ...s, log: [] }; // the poller feeds the log to playback; this just hides the buttons now
			tera = false;
		} catch (e) {
			// 409: already answered (another tab, or a double click); the next poll catches up
			if (!(e instanceof ApiError && e.status === 409)) error = e instanceof Error ? e.message : String(e);
		} finally {
			sending = false;
		}
	}

	async function forfeit() {
		if (!confirm('Forfeit this battle?')) return;
		try {
			st = await api.forfeit(id).then((s) => ({ ...s, log: [] }));
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		}
	}

	function newBattle() {
		current.clear();
		goto(resolve('/'));
	}

	const SPEEDS: [Speed, string][] = [[1, '1×'], [2, '2×'], [0, 'Skip']];
	const hpLine = (m: OwnMon | undefined) =>
		m ? `${Math.round(m.hp_fraction * 100)}%${m.status ? ` · ${m.status.toUpperCase()}` : ''}` : '';
</script>

{#if gone}
	<div class="panel center">
		<h2>This battle is gone</h2>
		<p class="muted">It ended a while ago, or the server restarted.</p>
		<button class="primary" onclick={newBattle}>Start a new battle</button>
	</div>
{:else if !st || st.status === 'starting'}
	<div class="panel center"><div class="spinner"></div><p class="muted">Connecting to the battle…</p></div>
{:else}
	<div class="bar">
		<span class="turn">{pb.scene.turn ? `Turn ${pb.scene.turn}` : 'Team preview'}</span>
		<span class="spacer"></span>
		<span class="speed" role="group" aria-label="Animation speed">
			{#each SPEEDS as [s, label] (s)}
				<button class={{ on: pb.speed === s }} onclick={() => pb.setSpeed(s)}>{label}</button>
			{/each}
		</span>
		{#if !over}<button onclick={forfeit}>Forfeit</button>{/if}
	</div>

	<div class="layout">
		<div class="main">
			<div class="arena-wrap">
				<Arena scene={pb.scene} fx={pb.fx} {caption} {preview} />
				{#if done}
					<div class={['result', st.result ?? 'error']}>
						{#if st.status === 'finished'}
							<h2>{st.result === 'won' ? 'Victory!' : st.result === 'lost' ? 'Defeat' : 'Tie'}</h2>
							<div class="team">
								{#each st.team as m (m.id)}
									<span class={{ out: m.fainted }}><Sprite sprite={m.sprite} name={m.name} types={m.types} still scale={0.8} /></span>
								{/each}
							</div>
						{:else}
							<h2>Something went wrong</h2>
							<p>{st.error}</p>
						{/if}
						<button class="primary" onclick={newBattle}>{st.status === 'finished' ? 'Battle again' : 'Back to teams'}</button>
					</div>
				{/if}
			</div>

			{#if !over}<section class="controls">
				{#if opts && st.kind === 'teampreview'}
					<div class="choices leads">
						{#each opts.leads ?? [] as lead (lead)}
							{@render monButton(lead, () => send({ lead }), byId.get(lead)?.moves.map((mv) => mv.name).join(' · ') ?? '')}
						{/each}
					</div>
				{:else if opts}
					{#if opts.moves?.length}
						<div class="choices moves">
							{#each opts.moves as mv (mv.id)}
								<button class="move" disabled={sending} style:--c={typeColor(mv.type)} onclick={() => send({ move: mv.id, tera })}>
									<strong>{mv.name}</strong>
									<small>
										<TypeBadge type={mv.type} />
										<span>{mv.base_power ? `${mv.base_power} BP` : mv.category}</span>
										<span class="pp">{mv.pp}/{mv.max_pp} PP</span>
									</small>
								</button>
							{/each}
						</div>
						{#if opts.can_tera && active?.tera_type}
							<label class={['tera', { on: tera }]} style:--c={typeColor(active.tera_type)}>
								<input type="checkbox" bind:checked={tera} />
								<span class="gem"></span> Terastallize into <TypeBadge type={active.tera_type} />
							</label>
						{/if}
					{/if}
					{#if opts.switches?.length}
						{#if opts.moves?.length}<h3>Switch</h3>{/if}
						{#if opts.trapped}<p class="muted">You're trapped and can't switch.</p>{/if}
						<div class="choices switches">
							{#each opts.switches as sw (sw)}
								{@render monButton(sw, () => send({ switch: sw }), hpLine(byId.get(sw)))}
							{/each}
						</div>
					{/if}
				{:else if !pb.busy}
					<p class="muted waiting">The bot is thinking…</p>
				{/if}
				{#if error}<p class="error">{error}</p>{/if}
			</section>{/if}
		</div>

		<BattleLog lines={pb.played} {me} />
	</div>
{/if}

{#snippet monButton(key: string, onclick: () => void, detail: string)}
	{@render monButtonFor(byId.get(key), key, onclick, detail)}
{/snippet}

{#snippet monButtonFor(m: OwnMon | undefined, key: string, onclick: () => void, detail: string)}
	<button class="mon" disabled={sending} {onclick} style:--c={typeColor(m?.types[0])}>
		{#if m}<Sprite sprite={m.sprite} name={m.name} types={m.types} still scale={0.55} />{/if}
		<span>
			<strong>{m?.name ?? key}</strong>
			<small>{detail}</small>
			{#if m}<i class="hp" style:--f={m.hp_fraction}></i>{/if}
		</span>
	</button>
{/snippet}

<style>
	.center { text-align: center; display: grid; gap: 0.75rem; justify-items: center; padding: 2.5rem; }
	.spinner { width: 2rem; height: 2rem; border-radius: 50%; border: 3px solid var(--line); border-top-color: var(--accent); animation: spin 0.8s linear infinite; }
	@keyframes spin { to { transform: rotate(1turn); } }
	.bar { display: flex; align-items: center; gap: 0.75rem; margin-bottom: 0.75rem; }
	.turn { font-weight: 800; font-size: 1.1rem; }
	.spacer { flex: 1; }
	.speed { display: inline-flex; border: 1px solid var(--line); border-radius: 8px; overflow: hidden; }
	.speed button { border: 0; border-radius: 0; padding: 0.35rem 0.65rem; font-size: 0.8rem; }
	.speed button.on { background: var(--ink); color: white; }

	.layout { display: grid; grid-template-columns: minmax(0, 1fr) 300px; gap: 1rem; align-items: start; }
	.main { display: grid; gap: 1rem; }
	.arena-wrap { position: relative; }

	.result { position: absolute; inset: 0; display: grid; place-content: center; justify-items: center; gap: 0.9rem;
		border-radius: 16px; color: white; text-align: center; background: rgb(14 17 28 / 0.72); backdrop-filter: blur(3px);
		animation: fade 0.5s ease-out; }
	.result h2 { font-size: clamp(2rem, 6vw, 3.2rem); font-style: italic; letter-spacing: 0.02em; text-shadow: 0 4px 0 rgb(0 0 0 / 0.35); }
	.result.won h2 { color: #f6c445; }
	.result .team { display: flex; gap: 0.4rem; align-items: flex-end; }
	.result .out { filter: grayscale(1); opacity: 0.45; }
	@keyframes fade { from { opacity: 0; } }

	.controls { display: grid; gap: 0.7rem; }
	.controls h3 { font-size: 0.8rem; text-transform: uppercase; letter-spacing: 0.08em; color: var(--muted); }
	.choices { display: grid; gap: 0.5rem; }
	.moves { grid-template-columns: repeat(2, minmax(0, 1fr)); }
	.switches, .leads { grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); }

	.move { display: grid; gap: 0.35rem; text-align: left; padding: 0.7rem 0.9rem; border: 0; color: white;
		background: linear-gradient(120deg, var(--c), color-mix(in srgb, var(--c) 70%, black));
		box-shadow: inset 0 -3px 0 rgb(0 0 0 / 0.2), 0 3px 10px color-mix(in srgb, var(--c) 30%, transparent); }
	.move strong { font-size: 1rem; text-shadow: 0 1px 2px rgb(0 0 0 / 0.35); }
	.move small { display: flex; gap: 0.45rem; align-items: center; font-size: 0.75rem; opacity: 0.95; }
	.move :global(.badge) { background: rgb(0 0 0 / 0.25) !important; }
	.move .pp { margin-left: auto; font-variant-numeric: tabular-nums; }
	.move:hover:not(:disabled) { transform: translateY(-2px); box-shadow: inset 0 -3px 0 rgb(0 0 0 / 0.2), 0 8px 18px color-mix(in srgb, var(--c) 45%, transparent); }

	.mon { display: flex; align-items: center; gap: 0.5rem; text-align: left; padding: 0.35rem 0.7rem 0.35rem 0.35rem;
		border-left: 4px solid var(--c); min-width: 0; overflow: hidden; }
	.mon > span { display: grid; gap: 0.15rem; min-width: 0; flex: 1; }
	.mon strong { font-size: 0.9rem; }
	.mon small { font-size: 0.72rem; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
	.mon .hp { display: block; height: 4px; border-radius: 99px; background: linear-gradient(90deg, #3bb26b calc(var(--f) * 100%), #e9e6df 0); }
	.mon :global(img), .mon :global(.badge) { flex: none; }

	.tera { display: flex; align-items: center; gap: 0.5rem; width: fit-content; padding: 0.45rem 0.8rem; border-radius: 99px;
		font-size: 0.85rem; font-weight: 700; cursor: pointer; border: 2px solid color-mix(in srgb, var(--c) 50%, var(--line)); background: var(--panel); transition: all 0.2s; }
	.tera input { position: absolute; opacity: 0; pointer-events: none; }
	.tera .gem { width: 0.9rem; height: 0.9rem; clip-path: polygon(50% 0, 100% 40%, 80% 100%, 20% 100%, 0 40%); background: var(--c); opacity: 0.5; transition: all 0.2s; }
	.tera.on { background: color-mix(in srgb, var(--c) 15%, white); border-color: var(--c); box-shadow: 0 0 14px color-mix(in srgb, var(--c) 50%, transparent); }
	.tera.on .gem { opacity: 1; transform: rotate(180deg) scale(1.2); }
	.tera:focus-within { outline: 2px solid var(--c); outline-offset: 2px; }

	.waiting { margin: 0; animation: pulse 1.4s ease-in-out infinite; }
	@keyframes pulse { 50% { opacity: 0.4; } }
	@media (max-width: 860px) {
		.layout { grid-template-columns: 1fr; }
	}
	@media (max-width: 480px) {
		.moves { grid-template-columns: 1fr 1fr; }
		.move { padding: 0.55rem 0.6rem; }
		.move strong { font-size: 0.88rem; }
	}
</style>
