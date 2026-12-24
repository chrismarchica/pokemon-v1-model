<script lang="ts">
	import { readable, type LogLine } from '#lib/protocol.ts';

	let { lines, me }: { lines: string[]; me: string } = $props();
	const shown = $derived(lines.map((l) => readable(l, me)).filter((l): l is LogLine => l !== null));
	let box: HTMLDivElement | undefined = $state();

	$effect(() => {
		shown.length; // scroll to the newest line whenever one arrives
		box?.scrollTo({ top: box.scrollHeight, behavior: 'smooth' });
	});
</script>

<div class="log panel" bind:this={box}>
	{#each shown as line, i (i)}
		<p class={line.kind}>{line.text}</p>
	{:else}
		<p class="muted">The battle log will appear here.</p>
	{/each}
</div>

<style>
	.log { height: 100%; min-height: 16rem; max-height: 34rem; overflow-y: auto; font-size: 0.85rem; }
	p { margin: 0.15rem 0; }
	.turn { margin-top: 0.8rem; font-weight: 700; border-bottom: 1px solid var(--line); padding-bottom: 0.2rem; }
	.minor { color: var(--muted); padding-left: 0.75rem; }
	.result { margin-top: 0.8rem; font-weight: 800; color: var(--accent); }
</style>
