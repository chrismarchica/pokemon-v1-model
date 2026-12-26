<script lang="ts" generics="T">
	// A search-as-you-type dropdown. Shows the chosen value; typing filters the options.
	// Arrow keys move, Enter picks, Escape closes.
	import type { Snippet } from 'svelte';

	let {
		options,
		label,
		value,
		text,
		onpick,
		row,
		placeholder = 'Search…',
		limit = 60,
		disabled = false
	}: {
		options: T[];
		label: string; // for screen readers and the field caption
		value: string; // the chosen option's text, shown when closed
		text: (o: T) => string; // what the search matches and what is shown once picked
		onpick: (o: T | null) => void;
		row?: Snippet<[T]>;
		placeholder?: string;
		limit?: number;
		disabled?: boolean;
	} = $props();

	let open = $state(false);
	let query = $state('');
	let active = $state(0);
	let input: HTMLInputElement | undefined = $state();
	let list: HTMLUListElement | undefined = $state();
	const uid = `picker-${Math.random().toString(36).slice(2, 8)}`;

	const norm = (s: string) => s.toLowerCase().replace(/[^a-z0-9]/g, '');
	const shown = $derived.by(() => {
		const q = norm(query);
		if (!q) return options.slice(0, limit);
		const starts: T[] = [];
		const contains: T[] = [];
		for (const o of options) {
			const t = norm(text(o));
			if (t.startsWith(q)) starts.push(o);
			else if (t.includes(q)) contains.push(o);
		}
		return [...starts, ...contains].slice(0, limit);
	});

	function show() {
		if (disabled) return;
		open = true;
		query = '';
		active = 0;
	}

	function pick(o: T | null) {
		onpick(o);
		open = false;
		query = '';
		input?.blur();
	}

	function key(e: KeyboardEvent) {
		if (!open && (e.key === 'ArrowDown' || e.key === 'Enter')) return show();
		if (e.key === 'ArrowDown') active = Math.min(shown.length - 1, active + 1);
		else if (e.key === 'ArrowUp') active = Math.max(0, active - 1);
		else if (e.key === 'Enter' && shown[active]) pick(shown[active]);
		else if (e.key === 'Escape') open = false;
		else return;
		e.preventDefault();
		list?.children[active]?.scrollIntoView({ block: 'nearest' });
	}
</script>

<div class="picker">
	<input
		bind:this={input}
		{disabled}
		aria-label={label}
		role="combobox"
		aria-expanded={open}
		aria-controls={uid}
		aria-autocomplete="list"
		placeholder={value || placeholder}
		class={{ chosen: !!value }}
		value={open ? query : value}
		oninput={(e) => {
			query = e.currentTarget.value;
			active = 0;
			open = true;
		}}
		onfocus={show}
		onblur={() => setTimeout(() => (open = false), 150)}
		onkeydown={key}
	/>
	{#if open}
		<ul id={uid} role="listbox" bind:this={list}>
			{#if value}
				<li role="option" aria-selected="false" class="clear"><button type="button" tabindex="-1" onmousedown={() => pick(null)}>— none —</button></li>
			{/if}
			{#each shown as o, i (i)}
				<li role="option" aria-selected={i === active} class={{ active: i === active }}>
					<button type="button" tabindex="-1" onmousedown={() => pick(o)} onmouseenter={() => (active = i)}>
						{#if row}{@render row(o)}{:else}{text(o)}{/if}
					</button>
				</li>
			{:else}
				<li class="none">No matches</li>
			{/each}
		</ul>
	{/if}
</div>

<style>
	.picker { position: relative; }
	input { width: 100%; font: inherit; padding: 0.5rem 0.65rem; border: 1px solid var(--line); border-radius: 8px; background: var(--panel); }
	input:focus { outline: 2px solid var(--accent); outline-offset: -1px; border-color: transparent; }
	input.chosen::placeholder { color: var(--ink); }
	ul { position: absolute; z-index: 20; left: 0; right: 0; top: calc(100% + 4px); margin: 0; padding: 0.25rem; list-style: none;
		max-height: 20rem; overflow-y: auto; background: var(--panel); border: 1px solid var(--line); border-radius: 10px;
		box-shadow: 0 12px 30px rgb(0 0 0 / 0.15); min-width: 16rem; }
	li button { all: unset; box-sizing: border-box; display: block; width: 100%; padding: 0.4rem 0.5rem; border-radius: 6px; cursor: pointer; }
	li.active button { background: color-mix(in srgb, var(--accent) 10%, white); }
	.clear button { color: var(--muted); font-size: 0.85rem; }
	.none { padding: 0.5rem; color: var(--muted); font-size: 0.85rem; }
</style>
