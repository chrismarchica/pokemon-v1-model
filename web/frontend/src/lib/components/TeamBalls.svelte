<script lang="ts">
	import type { Ball } from '#lib/scene.ts';

	let { balls, size = 6 }: { balls: Ball[]; size?: number } = $props();
	const unseen = $derived(Math.max(0, size - balls.length));
	const tip = (b: Ball) =>
		`${b.name}${b.fainted ? ' (fainted)' : ` ${Math.round(b.hp * 100)}%`}${b.status && !b.fainted ? ` ${b.status.toUpperCase()}` : ''}`;
</script>

<div class="balls">
	{#each balls as b, i (i)}
		<span class={['ball', { fainted: b.fainted, status: !!b.status && !b.fainted, active: b.active }]} title={tip(b)}></span>
	{/each}
	{#each { length: unseen }, i (i)}
		<span class="ball unseen" title="Not seen yet"></span>
	{/each}
</div>

<style>
	.balls { display: flex; gap: 3px; }
	.ball {
		width: 12px;
		height: 12px;
		border-radius: 50%;
		background: linear-gradient(#e0533f 0 44%, #1d1d1f 44% 56%, #f4f4f4 56%);
		box-shadow: 0 0 0 1px rgb(0 0 0 / 0.35);
		position: relative;
	}
	.ball::after {
		content: '';
		position: absolute;
		inset: 4px;
		border-radius: 50%;
		background: #f4f4f4;
		box-shadow: 0 0 0 1px #1d1d1f;
	}
	.status { background: linear-gradient(#e3a21c 0 44%, #1d1d1f 44% 56%, #f4f4f4 56%); }
	.fainted { filter: grayscale(1); opacity: 0.4; }
	.unseen { background: transparent; box-shadow: inset 0 0 0 1.5px rgb(255 255 255 / 0.45); }
	.unseen::after { display: none; }
	.active { outline: 2px solid rgb(255 255 255 / 0.85); outline-offset: 1px; }
</style>
