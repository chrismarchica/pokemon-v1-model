<script lang="ts">
	import '../app.css';
	import favicon from '#lib/assets/favicon.svg';
	import type { LayoutProps } from './$types';

	let { children }: LayoutProps = $props();
</script>

<svelte:head>
	<link rel="icon" href={favicon} />
	<title>Battle the pokeml bot</title>
</svelte:head>

<header>
	<a href="/">pokeml</a>
	<span class="muted">Gen 9 OU against a bot trained on human games and self-play</span>
</header>

<main>{@render children()}</main>

<style>
	header {
		display: flex;
		align-items: baseline;
		gap: 1rem;
		padding: 1rem 1.5rem;
		border-bottom: 1px solid var(--line);
		background: var(--panel);
	}
	header a { font-weight: 800; font-size: 1.2rem; color: var(--accent); text-decoration: none; }
	main { max-width: 1100px; margin: 0 auto; padding: 1.5rem; }
	@media (max-width: 600px) { header span { display: none; } main { padding: 0.75rem; } }
</style>
