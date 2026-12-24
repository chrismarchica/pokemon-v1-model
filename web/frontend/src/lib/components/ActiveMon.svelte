<script lang="ts">
	import type { OwnMon, TheirMon } from '#lib/types.ts';
	import { STATUS, STAT_NAMES } from '#lib/pokemon.ts';
	import HpBar from './HpBar.svelte';
	import TypeBadge from './TypeBadge.svelte';

	let { mon, mine }: { mon: OwnMon | TheirMon | undefined; mine: boolean } = $props();
	const own = $derived(mine ? (mon as OwnMon) : undefined);
	const label = $derived(own && own.hp != null && own.max_hp ? `${own.hp}/${own.max_hp}` : '');
	const boosts = $derived(Object.entries(mon?.boosts ?? {}));
</script>

<div class={['active panel', { mine }]}>
	{#if mon}
		<div class="top">
			<h2>{mon.name}</h2>
			<span class="muted">L{mon.level}</span>
			{#if mon.status}<span class="status s-{mon.status}">{STATUS[mon.status] ?? mon.status}</span>{/if}
			{#if mon.terastallized}<TypeBadge type={mon.tera_type} prefix="Tera " />{/if}
		</div>
		<HpBar fraction={mon.hp_fraction} {label} />
		<div class="details muted">
			{#if mon.item}<span>{mon.item === 'none' ? 'No item' : mon.item}</span>{/if}
			{#if mon.ability}<span>{mon.ability}</span>{/if}
			{#if own && !own.terastallized && own.tera_type}<span>Tera: <TypeBadge type={own.tera_type} /></span>{/if}
		</div>
		{#if boosts.length}
			<div class="boosts">
				{#each boosts as [stat, n] (stat)}
					<span class={{ down: n < 0 }}>{STAT_NAMES[stat] ?? stat} {n > 0 ? '+' : ''}{n}</span>
				{/each}
			</div>
		{/if}
	{:else}
		<p class="muted">—</p>
	{/if}
</div>

<style>
	.active { display: grid; gap: 0.5rem; min-height: 8.5rem; }
	.mine { border-color: #cdd9cf; }
	.top { display: flex; align-items: baseline; gap: 0.5rem; flex-wrap: wrap; }
	.details { display: flex; gap: 0.75rem; flex-wrap: wrap; font-size: 0.85rem; }
	.status { font-size: 0.7rem; font-weight: 700; padding: 0.1rem 0.4rem; border-radius: 4px; color: white; background: #888; }
	.s-brn { background: #e0533f; } .s-par { background: #d6a400; } .s-slp { background: #8a8a8a; }
	.s-frz { background: #5fb7d6; } .s-psn, .s-tox { background: #9a3f9a; }
	.boosts { display: flex; gap: 0.35rem; flex-wrap: wrap; }
	.boosts span { font-size: 0.75rem; padding: 0.1rem 0.4rem; border-radius: 4px; background: #e5f3e8; color: #22663a; }
	.boosts span.down { background: #fbe6e3; color: #9b2a1c; }
</style>
