<script lang="ts">
	import { onMount } from 'svelte';
	import { SvelteMap } from 'svelte/reactivity';
	import { goto } from '$app/navigation';
	import { resolve } from '$app/paths';
	import { ApiError, api, current } from '#lib/api.ts';
	import type { Dex, DexMove, DexSpecies } from '#lib/types.ts';
	import {
		MAX_EV, MAX_EVS, STATS, STAT_LABEL, TYPES, emptyTeam, evTotal, exportTeam, importTeam, natureMod, newSet,
		saved, statValue, type MonSet, type Stat, type Team
	} from '#lib/builder.ts';
	import { typeColor } from '#lib/pokemon.ts';
	import Picker from '#lib/components/Picker.svelte';
	import Sprite from '#lib/components/Sprite.svelte';
	import TypeBadge from '#lib/components/TypeBadge.svelte';

	let dex = $state<Dex | null>(null);
	let loadError = $state('');
	let team = $state<Team>(emptyTeam());
	let sel = $state(0);
	let panel = $state<'none' | 'import' | 'export'>('none');
	let importText = $state('');
	let importProblems = $state<string[]>([]);
	let busy = $state<'' | 'check' | 'start'>('');
	let result = $state<{ ok: boolean; message: string; errors: string[] } | null>(null);
	let copied = $state(false);
	const pools = new SvelteMap<string, DexMove[]>();

	const set = $derived(team[sel]);
	const byId = $derived(new Map((dex?.species ?? []).map((s) => [s.id, s])));
	const sp = $derived(set ? byId.get(set.species) : undefined);
	const pool = $derived(set ? pools.get(set.species) : undefined);
	const filled = $derived(team.filter(Boolean).length);
	const text = $derived(exportTeam(team));
	const used = $derived(set ? evTotal(set.evs) : 0);
	const itemDesc = $derived(new Map((dex?.items ?? []).map((i) => [i.name, i.desc])));
	const moveInfo = $derived(new Map((pool ?? []).map((m) => [m.name, m])));

	onMount(async () => {
		team = saved.load();
		try {
			dex = await api.dex();
		} catch (e) {
			loadError = e instanceof Error ? e.message : String(e);
		}
	});

	// keep the team in the browser between visits
	$effect(() => {
		const snapshot = $state.snapshot(team);
		saved.save(snapshot);
	});

	// fetch a species' moves the first time it is opened
	$effect(() => {
		const id = set?.species;
		if (!id || pools.has(id)) return;
		api.movepool(id).then((r) => pools.set(id, r.moves)).catch(() => pools.set(id, []));
	});

	function changed() {
		result = null;
	}

	function pickSpecies(s: DexSpecies | null) {
		changed();
		team[sel] = s && dex ? newSet(s, dex) : null;
	}

	function setEv(stat: Stat, value: number) {
		if (!set) return;
		const others = used - set.evs[stat];
		// EVs only count in steps of 4, so a stat never gets stuck on a leftover 2
		set.evs[stat] = Math.max(0, Math.floor(Math.min(MAX_EV, MAX_EVS - others, value) / 4) * 4);
		changed();
	}

	function setIv(stat: Stat, value: number) {
		if (!set) return;
		set.ivs[stat] = Math.max(0, Math.min(31, Math.round(value) || 0));
		changed();
	}

	function doImport() {
		if (!dex) return;
		if (filled && !confirm('Replace your current team with the imported one?')) return;
		const r = importTeam(importText, dex);
		team = r.team;
		importProblems = r.problems;
		sel = 0;
		changed();
		if (!r.problems.length) panel = 'none';
	}

	function clearTeam() {
		if (!confirm('Remove all six Pokémon?')) return;
		team = emptyTeam();
		sel = 0;
		changed();
	}

	async function copy() {
		await navigator.clipboard.writeText(text);
		copied = true;
		setTimeout(() => (copied = false), 1500);
	}

	function failure(e: unknown) {
		const errors = e instanceof ApiError ? e.errors : [];
		result = { ok: false, message: errors.length ? 'Showdown rejected this team:' : e instanceof Error ? e.message : String(e), errors };
	}

	async function check() {
		busy = 'check';
		try {
			await api.checkTeam(text);
			result = { ok: true, message: 'This team is legal in Gen 9 OU.', errors: [] };
		} catch (e) {
			failure(e);
		} finally {
			busy = '';
		}
	}

	async function battle() {
		busy = 'start';
		try {
			const s = await api.start({ team: text });
			current.set(s.id);
			await goto(resolve('/battle/[id]', { id: s.id }));
		} catch (e) {
			failure(e);
			busy = '';
		}
	}

	const natureLabel = (n: { name: string; plus: string | null; minus: string | null }) =>
		n.plus && n.minus ? `${n.name} (+${STAT_LABEL[n.plus as Stat]} −${STAT_LABEL[n.minus as Stat]})` : `${n.name} (neutral)`;
	const tierRank = (t: string) => ['OU', 'UUBL', 'UU', 'RUBL', 'RU', 'NUBL', 'NU', 'PUBL', 'PU', 'ZUBL', 'ZU'].indexOf(t.replace(/[()]/g, ''));
	// OU Pokémon first, then lower tiers, so the likeliest picks are at the top
	const speciesOptions = $derived(
		[...(dex?.species ?? [])].sort((a, b) => {
			const ra = tierRank(a.tier), rb = tierRank(b.tier);
			return (ra < 0 ? 99 : ra) - (rb < 0 ? 99 : rb) || a.name.localeCompare(b.name);
		})
	);
	const acc = (a: number | null) => (a == null ? 'never misses' : `${a}%`);
	const barColor = (v: number) => `hsl(${Math.min(140, v * 0.8)}, 65%, 48%)`;
</script>

<div class="top">
	<div>
		<a class="back" href={resolve('/')}>← Teams</a>
		<h1>Build your team</h1>
	</div>
	<div class="actions">
		<button class={{ on: panel === 'import' }} onclick={() => (panel = panel === 'import' ? 'none' : 'import')}>Import</button>
		<button class={{ on: panel === 'export' }} disabled={!filled} onclick={() => (panel = panel === 'export' ? 'none' : 'export')}>Export</button>
		<button disabled={!filled} onclick={clearTeam}>Clear</button>
	</div>
</div>

{#if panel === 'import'}
	<div class="panel io">
		<p class="muted">Paste a team in Showdown's export format (Teambuilder → Import/Export). It replaces the team below.</p>
		<textarea rows="12" bind:value={importText} placeholder={'Great Tusk @ Booster Energy\nAbility: Protosynthesis\n…'}></textarea>
		{#if importProblems.length}<ul class="problems">{#each importProblems as p, i (i)}<li>{p}</li>{/each}</ul>{/if}
		<div><button class="primary" disabled={!dex || !importText.trim()} onclick={doImport}>Import team</button></div>
	</div>
{:else if panel === 'export'}
	<div class="panel io">
		<textarea rows="12" readonly value={text}></textarea>
		<div><button class="primary" onclick={copy}>{copied ? 'Copied!' : 'Copy to clipboard'}</button></div>
	</div>
{/if}

{#if loadError}
	<div class="panel error">The builder couldn't load Pokémon data: {loadError}</div>
{/if}

<div class="slots">
	{#each team as mon, i (i)}
		<button class={['slot', { sel: i === sel, empty: !mon }]} onclick={() => (sel = i)} style:--c={mon ? typeColor(byId.get(mon.species)?.types[0]) : undefined}>
			{#if mon}
				<Sprite sprite={byId.get(mon.species)?.sprite ?? mon.species} name={mon.name} types={byId.get(mon.species)?.types} still scale={0.5} />
				<span class="slot-name">{mon.name}</span>
				<span class="slot-moves">{mon.moves.filter(Boolean).length}/4 moves</span>
			{:else}
				<span class="plus">+</span>
				<span class="slot-name muted">Add Pokémon</span>
			{/if}
		</button>
	{/each}
</div>

<section class="editor panel">
	{#if !dex}
		<p class="muted">{loadError ? '' : 'Loading Pokémon…'}</p>
	{:else}
		<div class="species-row">
			<div class="portrait" style:--c={sp ? typeColor(sp.types[0]) : '#ccc'} style:--d={sp ? typeColor(sp.types[1] ?? sp.types[0]) : '#ccc'}>
				{#if set && sp}
					<Sprite sprite={sp.sprite} name={sp.name} types={sp.types} scale={1.3} />
				{:else}
					<span class="muted">Slot {sel + 1}</span>
				{/if}
			</div>
			<div class="species-fields">
				<div class="field">
					<span>Pokémon</span>
					<Picker label="Pokémon" options={speciesOptions} value={set?.name ?? ''} text={(s) => s.name} onpick={pickSpecies} placeholder="Choose a Pokémon…">
						{#snippet row(s)}
							<span class="opt">
								<Sprite sprite={s.sprite} name={s.name} types={s.types} still lazy scale={0.32} />
								<strong>{s.name}</strong>
								<span class="types">{#each s.types as t (t)}<TypeBadge type={t} />{/each}</span>
								<small class="tier">{s.tier}</small>
							</span>
						{/snippet}
					</Picker>
				</div>
				{#if sp}
					<div class="meta">
						{#each sp.types as t (t)}<TypeBadge type={t} />{/each}
						<span class="muted">{sp.tier} · base stat total {STATS.reduce((a, s) => a + sp.stats[s], 0)}</span>
					</div>
				{/if}
			</div>
		</div>

		{#if set && sp}
			<div class="grid">
				<div class="col">
					<div class="field">
						<span>Item</span>
						<Picker label="Item" options={dex.items} value={set.item} text={(i) => i.name} placeholder="No item"
							onpick={(i) => { set.item = i?.name ?? ''; changed(); }}>
							{#snippet row(i)}<span class="opt-text"><strong>{i.name}</strong><small>{i.desc}</small></span>{/snippet}
						</Picker>
						{#if set.item && itemDesc.get(set.item)}<small class="hint">{itemDesc.get(set.item)}</small>{/if}
					</div>

					<label class="field">
						<span>Ability</span>
						<select bind:value={set.ability} onchange={changed}>
							{#each sp.abilities as a (a)}<option value={dex.abilities[a]?.name}>{dex.abilities[a]?.name}</option>{/each}
						</select>
						<small class="hint">{Object.values(dex.abilities).find((a) => a.name === set.ability)?.desc}</small>
					</label>

					<div class="pair">
						<label class="field">
							<span>Tera type</span>
							<select bind:value={set.tera} onchange={changed} disabled={!!sp.tera} style:border-left="5px solid {typeColor(set.tera)}">
								{#each TYPES as t (t)}<option value={t}>{t[0].toUpperCase() + t.slice(1)}</option>{/each}
							</select>
						</label>
						<label class="field">
							<span>Nature</span>
							<select bind:value={set.nature} onchange={changed}>
								{#each dex.natures as n (n.name)}<option value={n.name}>{natureLabel(n)}</option>{/each}
							</select>
						</label>
					</div>

					<div class="field">
						<span>Moves</span>
						<div class="moves">
							{#each [0, 1, 2, 3] as m (m)}
								{@render moveSlot(set, m, moveInfo.get(set.moves[m]))}
							{/each}
						</div>
					</div>
				</div>

				<div class="col">
					<div class="field">
						<span>Stats <small class="muted">(level 100)</small></span>
						<div class={['ev-left', { over: used > MAX_EVS, full: used === MAX_EVS }]}>EVs left: {MAX_EVS - used} of {MAX_EVS}</div>
						<table class="stats">
							<thead><tr><th></th><th>Base</th><th>EVs</th><th></th><th>IVs</th><th>Total</th></tr></thead>
							<tbody>
								{#each STATS as st (st)}
									{@render statRow(set, sp, st, natureMod(set.nature, dex, st))}
								{/each}
							</tbody>
						</table>
					</div>
					<button class="remove" onclick={() => pickSpecies(null)}>Remove {set.name}</button>
				</div>
			</div>
		{:else}
			<p class="muted empty-hint">Pick a Pokémon for slot {sel + 1}. Pokémon from OU are listed first, then lower tiers; everything listed is allowed in Gen 9 OU.</p>
		{/if}
	{/if}
</section>

<div class="go">
	<span class="muted">{filled}/6 Pokémon</span>
	<span class="spacer"></span>
	<button disabled={filled < 6 || !!busy} onclick={check}>{busy === 'check' ? 'Checking…' : 'Check team'}</button>
	<button class="primary" disabled={filled < 6 || !!busy} onclick={battle}>{busy === 'start' ? 'Starting…' : 'Battle!'}</button>
</div>

{#if result}
	<div class={['panel', 'result', { ok: result.ok, error: !result.ok }]}>
		<strong>{result.message}</strong>
		{#if result.errors.length}<ul>{#each result.errors as e, i (i)}<li>{e}</li>{/each}</ul>{/if}
	</div>
{/if}

{#snippet moveSlot(set: MonSet, m: number, info: DexMove | undefined)}
	<div class="move-slot" style:--c={info ? typeColor(info.type) : 'var(--line)'}>
		<Picker label="Move {m + 1}" options={pool ?? []} value={set.moves[m]} text={(mv) => mv.name}
			placeholder={pool ? `Move ${m + 1}` : 'Loading moves…'} disabled={!pool}
			onpick={(mv) => { set.moves[m] = mv?.name ?? ''; changed(); }}>
			{#snippet row(mv)}
				<span class="opt-move">
					<strong>{mv.name}</strong>
					<TypeBadge type={mv.type} />
					<small class="cat">{mv.category}</small>
					<small class="num">{mv.power || '—'} BP · {acc(mv.accuracy)}</small>
					<small class="desc">{mv.desc}</small>
				</span>
			{/snippet}
		</Picker>
		{#if info}
			<small class="move-info"><TypeBadge type={info.type} /> {info.category} · {info.power || '—'} BP · {acc(info.accuracy)} · {info.pp} PP</small>
		{/if}
	</div>
{/snippet}

{#snippet statRow(set: MonSet, sp: DexSpecies, st: Stat, mod: number)}
	<tr>
		<th class={{ up: mod > 1, down: mod < 1 }}>{STAT_LABEL[st]}{mod > 1 ? '+' : mod < 1 ? '−' : ''}</th>
		<td class="base"><i style:width="{Math.min(100, sp.stats[st] / 2)}%" style:background={barColor(sp.stats[st])}></i><b>{sp.stats[st]}</b></td>
		<td class="slider"><input type="range" min="0" max={MAX_EV} step="4" value={set.evs[st]} aria-label="{STAT_LABEL[st]} EVs"
			oninput={(e) => setEv(st, Number(e.currentTarget.value))} /></td>
		<td><input class="num" type="number" min="0" max={MAX_EV} step="4" value={set.evs[st]} aria-label="{STAT_LABEL[st]} EVs"
			onchange={(e) => setEv(st, Number(e.currentTarget.value))} /></td>
		<td><input class="num" type="number" min="0" max="31" value={set.ivs[st]} aria-label="{STAT_LABEL[st]} IVs"
			onchange={(e) => setIv(st, Number(e.currentTarget.value))} /></td>
		<td class="total">{statValue(st, sp.stats[st], set.evs[st], set.ivs[st], mod)}</td>
	</tr>
{/snippet}

<style>
	.top { display: flex; align-items: flex-end; justify-content: space-between; gap: 1rem; flex-wrap: wrap; margin-bottom: 1rem; }
	.back { font-size: 0.85rem; color: var(--muted); text-decoration: none; }
	.back:hover { color: var(--accent); }
	h1 { font-size: clamp(1.5rem, 3.5vw, 2rem); margin-top: 0.2rem; }
	.actions { display: flex; gap: 0.5rem; }
	.actions button.on { background: var(--ink); color: white; border-color: var(--ink); }
	.io { display: grid; gap: 0.75rem; margin-bottom: 1rem; }
	.io p { margin: 0; }
	.problems { margin: 0; padding-left: 1.2rem; color: #8a5a00; font-size: 0.9rem; }

	.slots { display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: 0.5rem; margin-bottom: 0.75rem; }
	.slot { display: grid; justify-items: center; align-content: center; gap: 0.15rem; padding: 0.5rem 0.25rem; min-height: 7.5rem;
		border-radius: var(--radius); border-bottom: 4px solid var(--c, var(--line)); }
	.slot.sel { outline: 2px solid var(--accent); outline-offset: 1px; }
	.slot.empty { border-style: dashed; border-bottom-width: 1px; background: transparent; }
	.slot-name { font-weight: 700; font-size: 0.82rem; text-align: center; overflow: hidden; text-overflow: ellipsis; max-width: 100%; white-space: nowrap; }
	.slot-moves { font-size: 0.7rem; color: var(--muted); }
	.plus { font-size: 2rem; line-height: 1; color: var(--muted); }

	.editor { display: grid; gap: 1.25rem; }
	.species-row { display: flex; gap: 1rem; align-items: center; flex-wrap: wrap; }
	.portrait { width: 150px; height: 150px; flex: none; display: grid; place-items: end center; padding-bottom: 14px; border-radius: 16px; overflow: hidden;
		background: radial-gradient(ellipse 60% 14% at 50% 88%, rgb(0 0 0 / 0.15), transparent 70%),
			linear-gradient(160deg, color-mix(in srgb, var(--c) 30%, white), color-mix(in srgb, var(--d) 35%, white)); }
	.portrait .muted { align-self: center; }
	.species-fields { flex: 1; min-width: 14rem; display: grid; gap: 0.5rem; }
	.meta { display: flex; gap: 0.4rem; align-items: center; flex-wrap: wrap; font-size: 0.85rem; }

	.grid { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 1.5rem; }
	.col { display: grid; gap: 1rem; align-content: start; }
	.field { display: grid; gap: 0.35rem; }
	.field > span { font-size: 0.75rem; font-weight: 700; text-transform: uppercase; letter-spacing: 0.06em; color: var(--muted); }
	.hint { font-size: 0.78rem; color: var(--muted); }
	.pair { display: grid; grid-template-columns: 1fr 1fr; gap: 0.75rem; }
	select { font: inherit; padding: 0.5rem 0.6rem; border: 1px solid var(--line); border-radius: 8px; background: var(--panel); width: 100%; }

	.moves { display: grid; gap: 0.5rem; }
	.move-slot { display: grid; gap: 0.25rem; padding-left: 0.6rem; border-left: 4px solid var(--c); }
	.move-info { display: flex; gap: 0.35rem; align-items: center; font-size: 0.75rem; color: var(--muted); }

	.opt { display: flex; align-items: center; gap: 0.5rem; }
	.opt strong { flex: 1; font-size: 0.9rem; }
	.types { display: flex; gap: 0.2rem; }
	.tier { color: var(--muted); width: 2.6rem; text-align: right; }
	.opt-text { display: grid; gap: 0.1rem; }
	.opt-text small, .opt-move .desc { color: var(--muted); font-size: 0.75rem; }
	.opt-move { display: grid; grid-template-columns: 1fr auto auto auto; gap: 0.1rem 0.5rem; align-items: center; }
	.opt-move .desc { grid-column: 1 / -1; }
	.opt-move .cat, .opt-move .num { color: var(--muted); font-size: 0.75rem; }

	.ev-left { font-size: 0.85rem; font-weight: 600; }
	.ev-left.full { color: #2f8a50; }
	.ev-left.over { color: #b3261e; }
	.stats { width: 100%; border-collapse: collapse; font-size: 0.85rem; }
	.stats th, .stats td { padding: 0.25rem 0.3rem; text-align: left; }
	.stats thead th { font-size: 0.7rem; color: var(--muted); font-weight: 600; }
	.stats tbody th { width: 3rem; }
	.stats th.up { color: #2f8a50; }
	.stats th.down { color: #b3261e; }
	.base { width: 28%; position: relative; }
	.base i { display: block; height: 0.9rem; border-radius: 4px; min-width: 2px; }
	.base b { position: absolute; left: 0.6rem; top: 50%; translate: 0 -50%; font-size: 0.72rem; color: white; text-shadow: 0 1px 2px rgb(0 0 0 / 0.5); }
	.slider input { width: 100%; accent-color: var(--accent); }
	.num { width: 3.6rem; font: inherit; padding: 0.2rem 0.3rem; border: 1px solid var(--line); border-radius: 6px; }
	.total { font-weight: 800; font-variant-numeric: tabular-nums; text-align: right !important; }
	.remove { justify-self: start; color: #b3261e; }
	.empty-hint { margin: 0; }

	.go { position: sticky; bottom: 0; z-index: 5; display: flex; align-items: center; gap: 0.6rem; margin-top: 1rem; padding: 0.7rem 0;
		background: var(--bg); border-top: 1px solid var(--line); }
	.spacer { flex: 1; }
	.result { margin-top: 0.5rem; }
	.result.ok { border-color: #3bb26b; background: #f1faf4; color: #22663a; }
	.result ul { margin: 0.5rem 0 0; padding-left: 1.2rem; font-size: 0.9rem; }

	@media (max-width: 860px) {
		.grid { grid-template-columns: 1fr; }
		.slots { grid-template-columns: repeat(3, minmax(0, 1fr)); }
	}
	@media (max-width: 480px) {
		.portrait { width: 110px; height: 110px; }
		.pair { grid-template-columns: 1fr; }
		.stats td.slider { display: none; }
		.go { gap: 0.4rem; }
		.go .muted { font-size: 0.78rem; }
		.go button { padding: 0.5rem 0.65rem; font-size: 0.85rem; white-space: nowrap; }
	}
</style>
