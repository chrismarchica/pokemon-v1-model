<script lang="ts">
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { ApiError, api, current } from '#lib/api.ts';
	import type { TeamSummary } from '#lib/types.ts';
	import Sprite from '#lib/components/Sprite.svelte';
	import { exportTeam, saved, type MonSet } from '#lib/builder.ts';

	const PAGE = 48;
	let teams = $state<TeamSummary[]>([]);
	let total = $state(0);
	let loading = $state(false);
	let filter = $state('');
	let mine = $state<MonSet[]>([]); // the team saved in the builder, if any
	let starting = $state(false);
	let error = $state('');
	let problems = $state<string[]>([]);
	let resumable = $state<string | null>(null);

	// a few Pokémon from the first teams, standing on the hills in the banner
	const parade = $derived(
		teams.slice(0, 5).map((t, i) => ({ sprite: t.sprites[i % t.sprites.length], name: t.species[i % t.species.length] }))
	);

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
		mine = saved.load().filter((m): m is MonSet => m !== null);
		more();
		checkResume();
	});
</script>

<section class="hero">
	<div class="sky"></div>
	<div class="sun"></div>
	<span class="cloud c1"></span><span class="cloud c2"></span><span class="cloud c3"></span>
	<svg class="hills" viewBox="0 0 1440 260" preserveAspectRatio="none" aria-hidden="true">
		<path class="far" d="M0 150 C 180 90 320 120 480 135 S 820 70 1000 110 S 1300 140 1440 100 V260 H0Z" />
		<path class="mid" d="M0 190 C 220 140 420 175 640 170 S 1000 130 1200 160 S 1380 175 1440 165 V260 H0Z" />
		<path class="near" d="M0 230 C 260 200 520 222 760 215 S 1180 200 1440 215 V260 H0Z" />
	</svg>
	{#if parade.length}
		<div class="parade" aria-hidden="true">
			{#each parade as p, i (i)}
				<span style:--i={i}><Sprite sprite={p.sprite} name={p.name} still scale={0.75} /></span>
			{/each}
		</div>
	{/if}
	<div class="copy">
		<h1>Pick a team and battle the bot</h1>
		<p>
			Every team is legal in Gen 9 OU. The bot plays a random team from the same pool, and it only
			sees what an opponent would see.
		</p>
	</div>
</section>

{#if resumable}
	<div class="resume panel">
		<span>You have a battle in progress.</span>
		<button class="primary" onclick={() => goto(resolve('/battle/[id]', { id: resumable! }))}>Resume</button>
		<button onclick={() => { current.clear(); resumable = null; }}>Abandon</button>
	</div>
{/if}

<div class="tabs">
	<h2>Ready-made teams</h2>
	<span class="spacer"></span>
	<a class="build" href={resolve('/build')}>{mine.length ? 'Edit your team' : 'Build your own team'} →</a>
</div>

{#if error}
	<div class="panel error">
		<strong>{error}</strong>
		{#if problems.length}<ul>{#each problems as p, i (i)}<li>{p}</li>{/each}</ul>{/if}
	</div>
{/if}

{#if mine.length}
	<div class="yours panel">
		<div>
			<strong>Your team</strong>
			<span class="sprites">
				{#each mine as m, i (i)}<Sprite sprite={m.sprite} name={m.name} still scale={0.4} />{/each}
			</span>
		</div>
		<span class="spacer"></span>
		<a href={resolve('/build')}>Edit</a>
		<button class="primary" disabled={starting || mine.length < 6} title={mine.length < 6 ? 'A team needs six Pokémon' : ''}
			onclick={() => start({ team: exportTeam(mine) })}>Battle with it</button>
	</div>
{/if}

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

{#if starting}<p class="muted">Starting the battle…</p>{/if}

<style>
	/* full-width banner: an original scene drawn in CSS and SVG */
	.hero { position: relative; overflow: hidden; isolation: isolate; margin: -1.5rem calc(50% - 50vw) 1.5rem;
		min-height: 300px; display: flex; align-items: flex-start; }
	.sky { position: absolute; inset: 0; z-index: -3; background: linear-gradient(#5fb6ec, #a9dcf5 55%, #e6f5ef); }
	.sun { position: absolute; z-index: -3; right: 12%; top: -60px; width: 260px; height: 260px; border-radius: 50%;
		background: radial-gradient(circle, rgb(255 244 190) 0 22%, rgb(255 220 130 / 0.55) 38%, transparent 68%); }
	.cloud { position: absolute; z-index: -2; height: 34px; border-radius: 99px; background: rgb(255 255 255 / 0.85);
		box-shadow: 34px -16px 0 6px rgb(255 255 255 / 0.85), 74px -2px 0 0 rgb(255 255 255 / 0.8); animation: drift linear infinite; }
	.c1 { width: 120px; top: 70px; animation-duration: 70s; animation-delay: -10s; }
	.c2 { width: 90px; top: 140px; animation-duration: 95s; animation-delay: -55s; opacity: 0.8; }
	.c3 { width: 150px; top: 40px; animation-duration: 120s; animation-delay: -90s; opacity: 0.7; }
	@keyframes drift { from { left: -220px; } to { left: 100%; } }
	.hills { position: absolute; z-index: -1; left: 0; bottom: 0; width: 100%; height: 150px; }
	.far { fill: #9fcf86; } .mid { fill: #7fbe62; } .near { fill: var(--bg); }
	.parade { position: absolute; right: max(1.5rem, calc(50vw - 550px)); bottom: 26px; display: flex; align-items: flex-end; gap: 0.25rem; }
	.parade span { animation: hop 2.8s ease-in-out infinite; animation-delay: calc(var(--i) * -0.55s); }
	.copy { width: min(1100px, 100%); margin: 0 auto; padding: 2.75rem 1.5rem 0; color: #10324a; }
	.copy h1 { font-size: clamp(1.8rem, 4.5vw, 2.8rem); letter-spacing: -0.02em; text-shadow: 0 2px 0 rgb(255 255 255 / 0.5); }
	.copy p { max-width: 46ch; margin: 0.6rem 0 0; font-size: 1.02rem; color: #23506d; }
	@media (max-width: 760px) {
		.hero { min-height: 330px; margin-top: -0.75rem; }
		.parade { right: 50%; translate: 50% 0; bottom: 18px; scale: 0.8; transform-origin: 50% 100%; }
		.parade span:nth-child(n + 4) { display: none; }
		.copy { padding: 1.75rem 0.9rem 0; }
	}
	@media (prefers-reduced-motion: reduce) { .cloud, .parade span { animation: none; } }
	.resume { display: flex; align-items: center; gap: 0.75rem; margin-bottom: 1.25rem; border-color: var(--accent); }
	.resume span { flex: 1; font-weight: 600; }
	.tabs { display: flex; align-items: center; gap: 0.75rem; margin-bottom: 1rem; flex-wrap: wrap; }
	.tabs h2 { font-size: 1.15rem; }
	.spacer { flex: 1; }
	.build { font-weight: 700; color: white; background: var(--accent); padding: 0.5rem 0.95rem; border-radius: 8px; text-decoration: none; }
	.build:hover { filter: brightness(1.08); }
	.yours { display: flex; align-items: center; gap: 0.75rem; margin-bottom: 1rem; flex-wrap: wrap; border-color: var(--accent); }
	.yours > div { display: grid; gap: 0.25rem; }
	.yours .sprites { justify-content: flex-start; gap: 0.25rem; }
	.yours a { color: var(--ink); font-weight: 600; }
	.filter { width: 100%; max-width: 24rem; padding: 0.55rem 0.75rem; border: 1px solid var(--line); border-radius: 8px; font: inherit; margin-bottom: 1rem; }
	.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(250px, 1fr)); gap: 0.75rem; }
	.team { display: grid; gap: 0.35rem; text-align: left; padding: 0.85rem 1rem; border-radius: var(--radius); }
	.team:hover:not(:disabled) { border-color: var(--accent); }
	.name { font-weight: 700; font-size: 0.9rem; }
	.species { font-size: 0.78rem; color: var(--muted); line-height: 1.45; }
	.sprites { display: flex; justify-content: space-between; align-items: flex-end; min-height: 44px; }
	.team:hover:not(:disabled) .sprites :global(img) { animation: hop 0.4s ease-out; }
	.team:hover:not(:disabled) .sprites :global(img:nth-child(2n)) { animation-delay: 0.06s; }
	@keyframes hop { 0%, 100% { transform: none; } 40% { transform: translateY(-5px); } 55% { transform: none; } }
	.more { margin: 1.25rem auto 0; display: block; }
	.error { margin-bottom: 1rem; border-color: #f0c2bd; }
	.error ul { margin: 0.5rem 0 0; padding-left: 1.2rem; font-size: 0.9rem; }
</style>
