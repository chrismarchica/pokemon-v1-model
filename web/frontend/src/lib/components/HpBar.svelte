<script lang="ts">
	import { hpColor } from '#lib/pokemon.ts';

	let { fraction, label = '' }: { fraction: number; label?: string } = $props();
	const pct = $derived(Math.max(0, Math.min(1, fraction)) * 100);
</script>

<div class="hp" title={label || `${Math.round(pct)}%`}>
	<div class="bar"><div class="fill" style:width="{pct}%" style:background={hpColor(fraction)}></div></div>
	<span>{label || `${Math.round(pct)}%`}</span>
</div>

<style>
	.hp { display: flex; align-items: center; gap: 0.5rem; font-size: 0.8rem; font-variant-numeric: tabular-nums; }
	.bar { flex: 1; height: 8px; border-radius: 99px; background: #e9e6df; overflow: hidden; }
	.fill { height: 100%; border-radius: 99px; transition: width 0.6s ease, background 0.6s ease; }
	span { min-width: 4.5rem; text-align: right; color: var(--muted); }
</style>
