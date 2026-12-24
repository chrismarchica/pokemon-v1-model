<script lang="ts">
	import type { OwnMon, TheirMon } from '#lib/types.ts';
	import { hpColor } from '#lib/pokemon.ts';

	let { team, size = 6 }: { team: (OwnMon | TheirMon)[]; size?: number } = $props();
	const unseen = $derived(Math.max(0, size - team.length));
</script>

<div class="bench">
	{#each team as mon, i (i)}
		<span class={['pill', { active: mon.active, fainted: mon.fainted }]} title="{mon.name} {Math.round(mon.hp_fraction * 100)}%">
			<i style:background={mon.fainted ? '#bbb' : hpColor(mon.hp_fraction)}></i>{mon.name}
		</span>
	{/each}
	{#each { length: unseen }, i (i)}
		<span class="pill unknown">?</span>
	{/each}
</div>

<style>
	.bench { display: flex; gap: 0.35rem; flex-wrap: wrap; }
	.pill { display: inline-flex; align-items: center; gap: 0.35rem; font-size: 0.78rem; padding: 0.2rem 0.55rem; border-radius: 99px; background: var(--panel); border: 1px solid var(--line); }
	.pill i { width: 0.5rem; height: 0.5rem; border-radius: 50%; }
	.active { border-color: var(--ink); font-weight: 600; }
	.fainted { text-decoration: line-through; color: var(--muted); }
	.unknown { color: var(--muted); }
</style>
