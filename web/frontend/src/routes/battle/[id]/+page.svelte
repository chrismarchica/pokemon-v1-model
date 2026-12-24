<script lang="ts">
	import { untrack } from 'svelte';
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { page } from '$app/state';
	import { ApiError, api, current } from '#lib/api.ts';
	import type { BattleState, Choice, OwnMon } from '#lib/types.ts';
	import { typeColor } from '#lib/pokemon.ts';
	import ActiveMon from '#lib/components/ActiveMon.svelte';
	import BattleLog from '#lib/components/BattleLog.svelte';
	import Bench from '#lib/components/Bench.svelte';
	import TypeBadge from '#lib/components/TypeBadge.svelte';

	const id = $derived(page.params.id!);
	let st = $state<BattleState | null>(null);
	let log = $state<string[]>([]);
	let tera = $state(false);
	let sending = $state(false);
	let error = $state('');
	let gone = $state(false);

	const me = $derived(st?.team[0]?.id.slice(0, 2) ?? 'p1');
	const mine = $derived(st?.team.find((m) => m.active));
	const theirs = $derived(st?.opponent.find((m) => m.active));
	const opts = $derived(st?.status === 'your_turn' ? st.options : null);
	const byId = $derived(new Map((st?.team ?? []).map((m) => [m.id, m])));
	const over = $derived(st?.status === 'finished' || st?.status === 'error');

	const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

	/** Poll the battle until it ends; returns a function that stops polling. */
	function poll(battleId: string): () => void {
		let stopped = false;
		let since = 0; // log lines already fetched
		st = null;
		log = [];
		gone = false;
		(async () => {
			while (!stopped) {
				try {
					const s = await api.state(battleId, since);
					if (stopped) return;
					log.push(...s.log);
					since = s.log_next;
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
		return () => (stopped = true);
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
			st = { ...s, log: [] }; // the poller keeps fetching the log; this just hides the buttons now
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

	const switchInfo = (m: OwnMon | undefined) =>
		m ? `${Math.round(m.hp_fraction * 100)}% HP${m.status ? ` · ${m.status.toUpperCase()}` : ''}` : '';
</script>

{#if gone}
	<div class="panel center">
		<h2>This battle is gone</h2>
		<p class="muted">It ended a while ago, or the server restarted.</p>
		<button class="primary" onclick={newBattle}>Start a new battle</button>
	</div>
{:else if !st || st.status === 'starting'}
	<div class="panel center"><p class="muted">Connecting to the battle…</p></div>
{:else}
	<div class="bar">
		<span class="turn">{st.turn ? `Turn ${st.turn}` : 'Team preview'}</span>
		{#if st.field.weather.length || st.field.terrain.length}
			<span class="muted">{[...st.field.weather, ...st.field.terrain].join(' · ')}</span>
		{/if}
		<span class="spacer"></span>
		{#if !over}<button onclick={forfeit}>Forfeit</button>{/if}
	</div>

	{#if st.status === 'finished'}
		<div class={['result panel', { won: st.result === 'won' }]}>
			<h2>{st.result === 'won' ? 'You won!' : st.result === 'lost' ? 'The bot won.' : "It's a tie."}</h2>
			<button class="primary" onclick={newBattle}>Battle again</button>
		</div>
	{:else if st.status === 'error'}
		<div class="result panel error">
			<h2>Something went wrong</h2>
			<p>{st.error}</p>
			<button class="primary" onclick={newBattle}>Back to teams</button>
		</div>
	{/if}

	<div class="layout">
		<div class="field">
			<section>
				<div class="side-head"><h3>Opponent</h3><Bench team={st.opponent} /></div>
				{#if st.kind !== 'teampreview' && st.turn > 0}<ActiveMon mon={theirs} mine={false} />{/if}
				{#if Object.keys(st.field.their_side).length}
					<p class="hazards">Their side: {Object.keys(st.field.their_side).join(' · ')}</p>
				{/if}
			</section>

			<section>
				{#if st.kind !== 'teampreview' && st.turn > 0}<ActiveMon mon={mine} mine={true} />{/if}
				{#if Object.keys(st.field.your_side).length}
					<p class="hazards">Your side: {Object.keys(st.field.your_side).join(' · ')}</p>
				{/if}
				<div class="side-head"><h3>You</h3><Bench team={st.team} /></div>
			</section>

			{#if !over}<section class="controls panel">
				{#if opts && st.kind === 'teampreview'}
					<h3>Choose your lead</h3>
					<div class="choices leads">
						{#each opts.leads ?? [] as lead (lead)}
							<button disabled={sending} onclick={() => send({ lead })}>
								<strong>{byId.get(lead)?.name ?? lead}</strong>
								<small class="muted">{byId.get(lead)?.moves.map((mv) => mv.name).join(', ')}</small>
							</button>
						{/each}
					</div>
				{:else if opts}
					{#if opts.moves?.length}
						<div class="head">
							<h3>{opts.force_switch ? 'Switch in' : 'Attack'}</h3>
							{#if opts.can_tera && mine?.tera_type}
								<label class="tera" style:--c={typeColor(mine.tera_type)}>
									<input type="checkbox" bind:checked={tera} /> Terastallize
									<TypeBadge type={mine.tera_type} />
								</label>
							{/if}
						</div>
						<div class="choices moves">
							{#each opts.moves as mv (mv.id)}
								<button class="move" disabled={sending} style:--c={typeColor(mv.type)}
									onclick={() => send({ move: mv.id, tera })}>
									<strong>{mv.name}</strong>
									<small>
										<TypeBadge type={mv.type} />
										{mv.base_power ? `${mv.base_power} BP` : mv.category}
										· {mv.pp}/{mv.max_pp} PP
									</small>
								</button>
							{/each}
						</div>
					{/if}
					{#if opts.switches?.length}
						<h3>{opts.moves?.length ? 'Switch' : 'Choose your next Pokémon'}</h3>
						{#if opts.trapped}<p class="muted">You're trapped and can't switch.</p>{/if}
						<div class="choices switches">
							{#each opts.switches as sw (sw)}
								<button disabled={sending} onclick={() => send({ switch: sw })}>
									<strong>{byId.get(sw)?.name ?? sw}</strong>
									<small>{switchInfo(byId.get(sw))}</small>
								</button>
							{/each}
						</div>
					{/if}
				{:else}
					<p class="muted waiting">The bot is thinking…</p>
				{/if}
				{#if error}<p class="error">{error}</p>{/if}
			</section>{/if}
		</div>

		<BattleLog lines={log} {me} />
	</div>
{/if}

<style>
	.center { text-align: center; display: grid; gap: 0.75rem; justify-items: center; padding: 2.5rem; }
	.bar { display: flex; align-items: center; gap: 1rem; margin-bottom: 1rem; }
	.turn { font-weight: 800; font-size: 1.1rem; }
	.spacer { flex: 1; }
	.result { display: flex; align-items: center; justify-content: space-between; gap: 1rem; margin-bottom: 1rem; border-color: var(--ink); }
	.result.won { border-color: #3bb26b; background: #f1faf4; }
	.layout { display: grid; grid-template-columns: minmax(0, 1fr) 320px; gap: 1rem; align-items: start; }
	.field { display: grid; gap: 1rem; }
	section { display: grid; gap: 0.6rem; }
	.side-head { display: flex; align-items: center; gap: 0.75rem; flex-wrap: wrap; }
	.side-head h3 { font-size: 0.85rem; text-transform: uppercase; letter-spacing: 0.06em; color: var(--muted); min-width: 4.5rem; }
	.hazards { margin: 0; font-size: 0.8rem; color: #8a5a00; }
	.controls { gap: 0.75rem; }
	.controls h3 { font-size: 0.95rem; }
	.head { display: flex; align-items: center; justify-content: space-between; gap: 1rem; flex-wrap: wrap; }
	.choices { display: grid; gap: 0.5rem; }
	.moves { grid-template-columns: repeat(2, minmax(0, 1fr)); }
	.switches, .leads { grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); }
	.choices button { display: grid; gap: 0.25rem; text-align: left; }
	.choices small { font-size: 0.75rem; display: flex; gap: 0.35rem; align-items: center; flex-wrap: wrap; }
	.move { border-left: 5px solid var(--c); }
	.move:hover:not(:disabled) { background: color-mix(in srgb, var(--c) 8%, white); }
	.tera { display: flex; align-items: center; gap: 0.4rem; font-size: 0.85rem; font-weight: 600; cursor: pointer; }
	.tera input { accent-color: var(--c); }
	.waiting { margin: 0; animation: pulse 1.4s ease-in-out infinite; }
	@keyframes pulse { 50% { opacity: 0.4; } }
	@media (max-width: 860px) {
		.layout { grid-template-columns: 1fr; }
	}
</style>
