<script lang="ts">
	import type { Ball, SceneMon } from '#lib/scene.ts';
	import { STATUS, STAT_NAMES, hpColor } from '#lib/pokemon.ts';
	import TeamBalls from './TeamBalls.svelte';
	import TypeBadge from './TypeBadge.svelte';

	let { mon, balls, mine }: { mon: SceneMon | null; balls: Ball[]; mine: boolean } = $props();
	const pct = $derived(mon ? Math.max(0, Math.min(1, mon.hp)) * 100 : 0);
	const boosts = $derived(Object.entries(mon?.boosts ?? {}));
	const extra = $derived(
		[mon?.item && (mon.item === 'none' ? 'No item' : mon.item), mon?.ability].filter(Boolean).join(' · ')
	);
</script>

<div class={['box', { mine }]}>
	{#if mon}
		<div class="top">
			<strong class="name">{mon.name}</strong>
			<span class="lvl">Lv{mon.level}</span>
			{#if mon.status && !mon.fainted}<span class="status s-{mon.status}">{STATUS[mon.status] ?? mon.status}</span>{/if}
			{#if mon.tera}<TypeBadge type={mon.tera} prefix="Tera " />{/if}
		</div>
		<div class="hp">
			<span class="tag">HP</span>
			<div class="track"><div class="fill" style:width="{pct}%" style:background={hpColor(mon.hp)}></div></div>
		</div>
		<div class="under">
			<span class="num">{mon.fainted ? 'Fainted' : mon.hpText || `${Math.round(pct)}%`}</span>
			{#if boosts.length}
				<span class="boosts">
					{#each boosts as [stat, n] (stat)}
						<span class={{ down: n < 0 }}>{STAT_NAMES[stat] ?? stat} {n > 0 ? '+' : ''}{n}</span>
					{/each}
				</span>
			{/if}
		</div>
		{#if extra}<div class="extra">{extra}</div>{/if}
	{/if}
	<TeamBalls {balls} />
</div>

<style>
	.box {
		display: grid;
		gap: 0.3rem;
		width: min(17rem, 42vw);
		padding: 0.55rem 0.7rem 0.6rem;
		border-radius: 10px 10px 10px 2px;
		background: rgb(18 22 34 / 0.78);
		backdrop-filter: blur(6px);
		color: #fff;
		box-shadow: 0 6px 18px rgb(0 0 0 / 0.25), inset 0 1px 0 rgb(255 255 255 / 0.12);
	}
	.mine { border-radius: 10px 10px 2px 10px; }
	.top { display: flex; align-items: center; gap: 0.4rem; flex-wrap: wrap; }
	.name { font-size: 0.95rem; letter-spacing: 0.01em; }
	.lvl { font-size: 0.72rem; opacity: 0.7; }
	.status { font-size: 0.62rem; font-weight: 800; padding: 0.05rem 0.35rem; border-radius: 3px; background: #888; }
	.s-brn { background: #e0533f; } .s-par { background: #d6a400; } .s-slp { background: #8a8a8a; }
	.s-frz { background: #5fb7d6; } .s-psn, .s-tox { background: #9a3f9a; }
	.hp { display: flex; align-items: center; gap: 0.35rem; }
	.tag { font-size: 0.6rem; font-weight: 900; color: #f6c445; letter-spacing: 0.05em; }
	.track { flex: 1; height: 7px; border-radius: 99px; background: rgb(255 255 255 / 0.15); overflow: hidden; }
	.fill { height: 100%; border-radius: 99px; transition: width 0.7s cubic-bezier(0.3, 0.7, 0.3, 1), background 0.7s; }
	.under { display: flex; align-items: center; gap: 0.4rem; justify-content: space-between; flex-wrap: wrap; }
	.num { font-size: 0.75rem; font-variant-numeric: tabular-nums; opacity: 0.85; }
	.boosts { display: flex; gap: 0.25rem; flex-wrap: wrap; }
	.boosts span { font-size: 0.62rem; font-weight: 700; padding: 0.05rem 0.3rem; border-radius: 3px; background: #2f8a50; }
	.boosts span.down { background: #b8392a; }
	.extra { font-size: 0.68rem; opacity: 0.65; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
	@media (max-width: 600px) {
		.box { padding: 0.4rem 0.5rem; }
		.extra { display: none; }
		.name { font-size: 0.82rem; }
	}
</style>
