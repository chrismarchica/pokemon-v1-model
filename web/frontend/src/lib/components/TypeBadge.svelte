<script lang="ts">
	import { pretty, typeColor } from '#lib/pokemon.ts';

	let { type, prefix = '' }: { type: string | null | undefined; prefix?: string } = $props();
</script>

{#if type}
	<span class="badge" style:background={typeColor(type)}>{prefix}{pretty(type)}</span>
{/if}

<style>
	.badge {
		display: inline-block;
		color: white;
		font-size: 0.7rem;
		font-weight: 700;
		padding: 0.1rem 0.45rem;
		border-radius: 4px;
		text-transform: uppercase;
		letter-spacing: 0.03em;
	}
</style>
