<script lang="ts">
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { ApiError, api, current } from '#lib/api.ts';
	import type { TeamSummary } from '#lib/types.ts';
	import Sprite from '#lib/components/Sprite.svelte';

	const PAGE = 48;
	let teams = $state<TeamSummary[]>([]);
	let total = $state(0);
	let loading = $state(false);
	let filter = $state('');
	let tab = $state<'ready' | 'paste'>('ready');
	let pasted = $state('');
	let starting = $state(false);
	let error = $state('');
	let problems = $state<string[]>([]);
	let resumable = $state<string | null>(null);

	const shown = $derived.by(() => {
		const q = filter.trim().toLowerCase();
		return q ? teams.filter((t) => t.species.some((s) => s.toLowerCase().includes(q))) : teams;
	});

	async function more() {
		loading = true;
		try {
			const page = await api.teams(teams.length, PAGE);
			teams.push(...page.results);
			total = page.count;
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		} finally {
			loading = false;
		}
	}

	async function checkResume() {
		const id = current.get();
		if (!id) return;
		try {
			const s = await api.state(id, 1e7); // a huge `since` skips the log
			if (s.status === 'finished' || s.status === 'error') current.clear();
			else resumable = id;
		} catch {
			current.clear();
		}
	}

	async function start(team: { team_id: number } | { team: string }) {
		starting = true;
		error = '';
		problems = [];
		try {
			const s = await api.start(team);
			current.set(s.id);
			await goto(resolve('/battle/[id]', { id: s.id }));
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
			problems = e instanceof ApiError ? e.errors : [];
			starting = false;
		}
	}

	/** "competitive/team_10" -> "Sample team 10", "hl_05_26/team_000089" -> "Ladder team 89" */
	function label(name: string): string {
		const n = Number(name.match(/(\d+)$/)?.[1] ?? NaN);
		const kind = name.startsWith('competitive/') ? 'Sample team' : 'Ladder team';
		return Number.isNaN(n) ? name : `${kind} ${n}`;
	}

	// onMount, not $effect: more() reads `teams`, and an effect would rerun every time it grows
	onMount(() => {
		more();
		checkResume();
	});
</script>

{#if resumable}
	<div class="resume panel">
		<span>You have a battle in progress.</span>
		<button class="primary" onclick={() => goto(resolve('/battle/[id]', { id: resumable! }))}>Resume</button>
		<button onclick={() => { current.clear(); resumable = null; }}>Abandon</button>
	</div>
{/if}

<section class="intro">
	<h1>Pick a team and battle the bot</h1>
	<p class="muted">
		Every team is legal in Gen 9 OU. The bot plays a random team from the same pool, and it only
		sees what an opponent would see.
	</p>
</section>

<div class="tabs">
	<button class={{ on: tab === 'ready' }} onclick={() => (tab = 'ready')}>Ready-made teams</button>
	<button class={{ on: tab === 'paste' }} onclick={() => (tab = 'paste')}>Paste your own</button>
</div>

{#if error}
	<div class="panel error">
		<strong>{error}</strong>
		{#if problems.length}<ul>{#each problems as p, i (i)}<li>{p}</li>{/each}</ul>{/if}
	</div>
{/if}

{#if tab === 'ready'}
	<input class="filter" placeholder="Filter by Pokémon, e.g. Kingambit" bind:value={filter} />
	<div class="grid">
		{#each shown as t (t.id)}
			<button class="team" disabled={starting} onclick={() => start({ team_id: t.id })}>
				<span class="name">{label(t.name)}</span>
				<span class="sprites">
					{#each t.sprites as sprite, i (i)}
						<Sprite {sprite} name={t.species[i]} still lazy scale={0.29} />
					{/each}
				</span>
				<span class="species">{t.species.join(' · ')}</span>
			</button>
		{/each}
	</div>
	{#if teams.length < total}
		<button class="more" disabled={loading} onclick={more}>
			{loading ? 'Loading…' : `Show more (${teams.length} of ${total})`}
		</button>
	{/if}
{:else}
	<div class="paste panel">
		<p class="muted">Paste a team in Showdown's export format (Teambuilder → Import/Export).</p>
		<textarea rows="18" bind:value={pasted} placeholder={'Great Tusk @ Booster Energy\nAbility: Protosynthesis\nTera Type: Steel\nEVs: 252 Atk / 4 SpD / 252 Spe\nJolly Nature\n- Headlong Rush\n- Ice Spinner\n- Knock Off\n- Rapid Spin\n\n…'}></textarea>
		<button class="primary" disabled={starting || !pasted.trim()} onclick={() => start({ team: pasted })}>
			{starting ? 'Checking team…' : 'Battle with this team'}
		</button>
	</div>
{/if}

{#if starting}<p class="muted">Starting the battle…</p>{/if}

<style>
	.intro { margin-bottom: 1.25rem; }
	.intro p { max-width: 60ch; }
	.resume { display: flex; align-items: center; gap: 0.75rem; margin-bottom: 1.25rem; border-color: var(--accent); }
	.resume span { flex: 1; font-weight: 600; }
	.tabs { display: flex; gap: 0.5rem; margin-bottom: 1rem; }
	.tabs button.on { background: var(--ink); color: white; border-color: var(--ink); }
	.filter { width: 100%; max-width: 24rem; padding: 0.55rem 0.75rem; border: 1px solid var(--line); border-radius: 8px; font: inherit; margin-bottom: 1rem; }
	.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(250px, 1fr)); gap: 0.75rem; }
	.team { display: grid; gap: 0.35rem; text-align: left; padding: 0.85rem 1rem; border-radius: var(--radius); }
	.team:hover:not(:disabled) { border-color: var(--accent); }
	.name { font-weight: 700; font-size: 0.9rem; }
	.species { font-size: 0.78rem; color: var(--muted); line-height: 1.45; }
	.sprites { display: flex; justify-content: space-between; align-items: flex-end; min-height: 44px; }
	.team:hover:not(:disabled) .sprites :global(img) { animation: hop 0.4s ease-out; }
	.team:hover:not(:disabled) .sprites :global(img:nth-child(2n)) { animation-delay: 0.06s; }
	@keyframes hop { 40% { transform: translateY(-5px); } }
	.more { margin: 1.25rem auto 0; display: block; }
	.paste { display: grid; gap: 0.75rem; }
	.paste p { margin: 0; }
	.paste button { justify-self: start; }
	.error { margin-bottom: 1rem; border-color: #f0c2bd; }
	.error ul { margin: 0.5rem 0 0; padding-left: 1.2rem; font-size: 0.9rem; }
</style>
