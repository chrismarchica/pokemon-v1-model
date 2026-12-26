<script lang="ts" module>
	import { SvelteMap, SvelteSet } from 'svelte/reactivity';

	const failed = new SvelteSet<string>();
	const sizes = new SvelteMap<string, { w: number; h: number }>();
</script>

<script lang="ts">
	// A Pokémon sprite from Showdown's sprite server (loaded by the browser, never stored here).
	// Tries the animated 3D sprite, then the static pixel one, then draws a type-coloured badge.
	import { typeColor } from '#lib/pokemon.ts';

	let {
		sprite,
		name,
		types = [],
		back = false,
		still = false,
		lazy = false,
		scale = 1
	}: { sprite: string; name: string; types?: string[]; back?: boolean; still?: boolean; lazy?: boolean; scale?: number } = $props();

	const BASE = 'https://play.pokemonshowdown.com/sprites';
	const sources = $derived(
		still
			? [`${BASE}/gen5/${sprite}.png`]
			: [`${BASE}/${back ? 'ani-back' : 'ani'}/${sprite}.gif`, `${BASE}/${back ? 'gen5-back' : 'gen5'}/${sprite}.png`]
	);
	// shared by every sprite on the page: a file that failed once isn't asked for again
	const src = $derived(sources.find((s) => !failed.has(s)));
	// gen5 pixel sprites are all 96×96, so a still sprite has its size before it loads
	const natural = $derived((src && sizes.get(src)) || (still ? { w: 96, h: 96 } : undefined));
	const pixel = $derived(src?.endsWith('.png'));
	// pixel sprites are drawn on a 96px canvas with a lot of empty space; the 3D ones are cropped
	const size = $derived(natural ? { w: natural.w * scale * (pixel ? 1.25 : 1), h: natural.h * scale * (pixel ? 1.25 : 1) } : null);
</script>

{#if src}
	<img
		{src}
		alt={name}
		loading={lazy ? 'lazy' : undefined}
		title={name}
		class={{ pixel }}
		style:width={size ? `${size.w}px` : undefined}
		style:height={size ? `${size.h}px` : undefined}
		style:visibility={src && sizes.has(src) ? 'visible' : 'hidden'}
		onload={(e) => {
			const img = e.currentTarget as HTMLImageElement;
			sizes.set(img.src, { w: img.naturalWidth, h: img.naturalHeight });
		}}
		onerror={() => src && failed.add(src)}
	/>
{:else}
	<span
		class="badge"
		title={name}
		style:--a={typeColor(types[0])}
		style:--b={typeColor(types[1] ?? types[0])}
		style:width="{64 * scale}px"
		style:height="{64 * scale}px"
		style:font-size="{0.7 * scale}rem"
	>{name}</span>
{/if}

<style>
	img { display: block; object-fit: contain; }
	img.pixel { image-rendering: pixelated; }
	.badge {
		display: grid;
		place-items: center;
		text-align: center;
		border-radius: 50%;
		color: white;
		font-weight: 800;
		line-height: 1.1;
		padding: 0.4rem;
		background: linear-gradient(135deg, var(--a) 50%, var(--b) 50%);
		box-shadow: inset 0 -6px 0 rgb(0 0 0 / 0.18), 0 4px 10px rgb(0 0 0 / 0.2);
		text-shadow: 0 1px 2px rgb(0 0 0 / 0.5);
	}
</style>
