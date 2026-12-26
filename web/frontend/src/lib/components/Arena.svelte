<script lang="ts">
	// The battle scene: sky and ground that react to weather and terrain, the two active
	// Pokémon on their platforms, HP boxes, hazards, and the effects playback asks for.
	import { untrack } from 'svelte';
	import type { Fx, Scene, SideScene, Who } from '#lib/scene.ts';
	import type { OwnMon, TheirMon } from '#lib/types.ts';
	import HpBox from './HpBox.svelte';
	import Sprite from './Sprite.svelte';

	let {
		scene,
		fx,
		caption,
		preview = null
	}: {
		scene: Scene;
		fx: Fx[];
		caption: string;
		/** Both teams, shown lined up during team preview. */
		preview?: { mine: OwnMon[]; theirs: TheirMon[] } | null;
	} = $props();

	let width = $state(720);
	const k = $derived(Math.max(0.5, Math.min(1.3, width / 720))); // sprite scale for the stage size

	const weather = $derived(
		({ Rain: 'rain', 'Heavy rain': 'rain heavy', Sun: 'sun', 'Harsh sun': 'sun harsh', Sandstorm: 'sand', Snow: 'snow' } as Record<string, string>)[
			scene.weather ?? ''
		] ?? ''
	);
	const TERRAIN: Record<string, string> = {
		'Electric Terrain': '#f6d84a', 'Grassy Terrain': '#5fc46a', 'Psychic Terrain': '#c86ad8', 'Misty Terrain': '#f5a9da'
	};
	const terrain = $derived(scene.fields.map((f) => TERRAIN[f]).find(Boolean) ?? null);
	const trickRoom = $derived(scene.fields.includes('Trick Room'));

	// --- effects on the Pokémon themselves, played with the Web Animations API ---------------
	const movers: Partial<Record<Who, HTMLElement>> = {};
	const bodies: Partial<Record<Who, HTMLElement>> = {};
	let seen = 0;
	const calm = () => typeof matchMedia !== 'undefined' && matchMedia('(prefers-reduced-motion: reduce)').matches;

	function play(f: Fx) {
		if (calm() || f.kind === 'banner' || f.kind === 'float' || f.kind === 'boost') return;
		const body = bodies[f.who];
		const glow = (color: string, times = 1, ms = 600) =>
			body?.animate(
				[{ filter: 'none' }, { filter: `drop-shadow(0 0 ${14 * k}px ${color}) brightness(1.25)` }, { filter: 'none' }],
				{ duration: ms, iterations: times, easing: 'ease-in-out' }
			);
		if (f.kind === 'attack') {
			if (f.status) return void glow(f.color, 1, 700);
			const [dx, dy] = f.who === 'me' ? [70 * k, -45 * k] : [-60 * k, 40 * k];
			movers[f.who]?.animate(
				[{ transform: 'none' }, { transform: `translate(${-dx * 0.15}px, ${-dy * 0.15}px)`, offset: 0.25 },
					{ transform: `translate(${dx}px, ${dy}px)`, offset: 0.55 }, { transform: 'none' }],
				{ duration: 480, easing: 'ease-out' }
			);
		} else if (f.kind === 'hit') {
			body?.animate(
				[{ transform: 'none', filter: 'none' }, { transform: 'translateX(-9px)', filter: 'brightness(2.2)' },
					{ transform: 'translateX(8px)', filter: 'none' }, { transform: 'translateX(-6px)', filter: 'brightness(1.8)' },
					{ transform: 'translateX(4px)' }, { transform: 'none', filter: 'none' }],
				{ duration: 420, delay: 230, easing: 'linear' }
			);
		} else if (f.kind === 'pulse') {
			glow(f.color, 2, 420);
		} else if (f.kind === 'tera') {
			glow(f.color, 3, 400);
		}
	}

	$effect(() => {
		for (const f of fx) {
			if (f.id <= seen) continue;
			seen = f.id;
			untrack(() => play(f));
		}
	});

	const over = (who: Who) => fx.filter((f) => 'who' in f && f.who === who);
	const banners = $derived(fx.filter((f) => f.kind === 'banner'));

	const HAZARDS = ['Stealth Rock', 'Spikes', 'Toxic Spikes', 'Sticky Web'];
	const SCREENS: Record<string, string> = { Reflect: '#ff9a3c', 'Light Screen': '#4fd3ff', 'Aurora Veil': '#a8f0ff' };
	const screens = (s: SideScene) => Object.keys(s.conditions).filter((c) => c in SCREENS);
	const listed = (s: SideScene) => Object.entries(s.conditions).filter(([c]) => !HAZARDS.includes(c) && !(c in SCREENS));
</script>

{#snippet hazards(side: SideScene)}
	{#if side.conditions['Stealth Rock']}
		{#each [0, 40, 12, 32] as y, i (i)}
			<svg class="rock" viewBox="0 0 20 20" style:--i={i} style:--y="{y}%"><polygon points="3,14 7,4 14,2 18,10 13,18 6,18" /></svg>
		{/each}
	{/if}
	{#each { length: Math.min(3, side.conditions['Spikes'] ?? 0) }, layer (layer)}
		{#each [0, 1, 2] as i (i)}
			<svg class="spike" viewBox="0 0 10 10" style:--i={layer * 3 + i}><polygon points="0,10 5,0 10,10" /></svg>
		{/each}
	{/each}
	{#each { length: Math.min(2, side.conditions['Toxic Spikes'] ?? 0) }, layer (layer)}
		{#each [0, 1] as i (i)}
			<svg class="spike toxic" viewBox="0 0 10 10" style:--i={layer * 2 + i + 1}><polygon points="0,10 5,0 10,10" /></svg>
		{/each}
	{/each}
	{#if side.conditions['Sticky Web']}
		<svg class="web" viewBox="0 0 100 40">
			<g fill="none" stroke="white" stroke-width="0.8" opacity="0.75">
				<ellipse cx="50" cy="20" rx="45" ry="16" /><ellipse cx="50" cy="20" rx="30" ry="10.5" /><ellipse cx="50" cy="20" rx="15" ry="5" />
				<path d="M5 20H95M50 4V36M18 8L82 32M82 8L18 32" />
			</g>
		</svg>
	{/if}
{/snippet}

{#snippet overlays(who: Who)}
	{#each over(who) as f (f.id)}
		{#if f.kind === 'float'}
			<span class="float {f.tone}">{f.text}</span>
		{:else if f.kind === 'hit'}
			<span class="burst" style:--c={f.color}></span>
		{:else if f.kind === 'boost'}
			<span class={['arrows', { down: !f.up }]}>{f.up ? '▲▲▲' : '▼▼▼'}</span>
		{:else if f.kind === 'tera'}
			<span class="crystal" style:--c={f.color}></span>
		{/if}
	{/each}
{/snippet}

<div class="arena">
	<div class={['stage', weather, { trick: trickRoom }]} bind:clientWidth={width}>
		<div class="sky"></div>
		<div class="glow"></div>
		<div class="ground" style:--tint={terrain}></div>
		<div class="platform them"></div>
		<div class="platform me"></div>
		<div class="hz them">{@render hazards(scene.them)}</div>
		<div class="hz me">{@render hazards(scene.me)}</div>

		{#if preview}
			<div class="lineup them">
				{#each preview.theirs as m (m.species)}
					<Sprite sprite={m.sprite} name={m.name} types={m.types} still scale={0.85 * k} />
				{/each}
			</div>
			<div class="lineup me">
				{#each preview.mine as m (m.id)}
					<Sprite sprite={m.sprite} name={m.name} types={m.types} still scale={0.85 * k} />
				{/each}
			</div>
		{/if}

		{#each [['them', scene.them], ['me', scene.me]] as const as [who, side] (who)}
			<div class="slot {who}">
				{#if side.active}
					{#key side.active.key}
						<div class="enter" bind:this={movers[who]}>
							<div class={['body', { fainted: side.active.fainted }]} bind:this={bodies[who]}>
								<Sprite sprite={side.active.sprite} name={side.active.name} types={side.active.types}
									back={who === 'me'} scale={(who === 'me' ? 1.9 : 1.45) * k} />
							</div>
						</div>
					{/key}
				{/if}
				{#each screens(side) as s (s)}
					<span class="screen" style:--c={SCREENS[s]} title={s}></span>
				{/each}
				<div class="fx">{@render overlays(who)}</div>
			</div>
		{/each}

		<div class="weather"></div>

		{#if !preview}<div class="hud them">
			<HpBox mon={scene.them.active} balls={scene.them.balls} mine={false} />
			{#if listed(scene.them).length}<div class="conds">{listed(scene.them).map(([c]) => c).join(' · ')}</div>{/if}
		</div>
		<div class="hud me">
			{#if listed(scene.me).length}<div class="conds">{listed(scene.me).map(([c]) => c).join(' · ')}</div>{/if}
			<HpBox mon={scene.me.active} balls={scene.me.balls} mine={true} />
		</div>{/if}

		{#if scene.weather || scene.fields.length}
			<div class="field-tag">{[scene.weather, ...scene.fields].filter(Boolean).join(' · ')}</div>
		{/if}
		{#each banners as b (b.id)}
			{#if b.kind === 'banner'}<div class="banner">{b.text}</div>{/if}
		{/each}
	</div>
	<div class="caption" aria-live="polite">{caption}</div>
</div>

<style>
	.arena { border-radius: 16px; overflow: hidden; box-shadow: 0 10px 30px rgb(30 30 50 / 0.18); background: #141824; }
	.stage { position: relative; aspect-ratio: 16 / 10; overflow: hidden; isolation: isolate; }

	/* sky, sun glow, ground ---------------------------------------------------------------- */
	.sky { position: absolute; inset: 0 0 42% 0; background: linear-gradient(#7ec8f2, #bfe6f7 70%, #e3f4f0); transition: filter 1.2s; }
	.sky::before, .sky::after { /* two soft clouds drifting */
		content: ''; position: absolute; width: 26%; height: 16%; border-radius: 99px; background: rgb(255 255 255 / 0.75);
		filter: blur(2px); top: 18%; left: -30%; animation: drift 46s linear infinite;
		box-shadow: 30px -12px 0 6px rgb(255 255 255 / 0.7), 60px 2px 0 0 rgb(255 255 255 / 0.65);
	}
	.sky::after { top: 42%; width: 18%; height: 11%; animation-duration: 64s; animation-delay: -30s; opacity: 0.8; }
	@keyframes drift { to { left: 120%; } }
	.glow { position: absolute; inset: 0; pointer-events: none; opacity: 0; transition: opacity 1.2s; background: radial-gradient(circle at 85% 8%, rgb(255 236 150 / 0.95), rgb(255 190 90 / 0.35) 30%, transparent 60%); }
	.ground {
		position: absolute; inset: 58% 0 0 0;
		background: linear-gradient(color-mix(in srgb, var(--tint, #9fd46e) 30%, #a8d87a), color-mix(in srgb, var(--tint, #6fae4a) 35%, #5d9a43));
		transition: background 1s;
	}
	.ground::before { /* a horizon line of distant hills */
		content: ''; position: absolute; left: -5%; right: -5%; top: -9%; height: 18%; border-radius: 50% 50% 0 0 / 100% 100% 0 0;
		background: color-mix(in srgb, var(--tint, #7dbb5a) 30%, #86c164); opacity: 0.85;
	}
	.platform { position: absolute; border-radius: 50%; transform: translate(-50%, -50%);
		background: radial-gradient(ellipse at 50% 40%, #e9f2c8, #b6d08a 55%, #8fb267 72%, transparent 73%);
		box-shadow: 0 6px 0 -2px rgb(60 90 40 / 0.35);
	}
	.platform.them { left: 71%; top: 55%; width: 34%; height: 11%; }
	.platform.me { left: 26%; top: 93%; width: 48%; height: 16%; }

	/* Pokémon ------------------------------------------------------------------------------ */
	.slot { position: absolute; transform: translate(-50%, -100%); display: grid; justify-items: center; }
	.slot.them { left: 71%; top: 57%; }
	.slot.me { left: 26%; top: 99%; }
	.body { transition: transform 0.9s ease-in, opacity 0.9s ease-in; transform-origin: 50% 100%; filter: drop-shadow(0 6px 4px rgb(0 0 0 / 0.18)); }
	.body.fainted { transform: translateY(40%) scaleY(0.4); opacity: 0; }
	.slot.them .enter { animation: enter-them 0.7s cubic-bezier(0.2, 0.8, 0.3, 1.2); }
	.slot.me .enter { animation: enter-me 0.7s cubic-bezier(0.2, 0.8, 0.3, 1.2); }
	@keyframes enter-them { from { transform: translateX(60%) scale(0.2); opacity: 0; filter: brightness(4); } 60% { filter: brightness(2); } }
	@keyframes enter-me { from { transform: translateX(-60%) scale(0.2); opacity: 0; filter: brightness(4); } 60% { filter: brightness(2); } }

	.lineup { position: absolute; display: flex; align-items: flex-end; gap: 2%; }
	.lineup.them { right: 4%; top: 30%; }
	.lineup.me { left: 4%; bottom: 6%; }

	/* hazards and screens ------------------------------------------------------------------ */
	.hz { position: absolute; transform: translate(-50%, -50%); pointer-events: none; }
	.hz.them { left: 71%; top: 55%; width: 34%; height: 11%; }
	.hz.me { left: 26%; top: 93%; width: 48%; height: 16%; }
	.rock { position: absolute; width: 9%; fill: #8d7a5f; stroke: #5a4a36; stroke-width: 1.2;
		left: calc(8% + var(--i) * 24%); top: calc(-70% - var(--y)); animation: bob 3s ease-in-out infinite; animation-delay: calc(var(--i) * -0.7s); }
	@keyframes bob { 50% { translate: 0 -18%; } }
	.spike { position: absolute; width: 5%; fill: #5c6470; bottom: 20%; left: calc(4% + var(--i) * 11%); }
	.spike.toxic { fill: #9a3fb0; bottom: 6%; }
	.web { position: absolute; inset: 0; width: 100%; height: 100%; }
	.screen { position: absolute; inset: 5% -14% -4%; border-radius: 14px; pointer-events: none;
		background: linear-gradient(135deg, color-mix(in srgb, var(--c) 30%, transparent), transparent 70%);
		border: 2px solid color-mix(in srgb, var(--c) 60%, transparent); }

	/* weather ------------------------------------------------------------------------------- */
	.weather { position: absolute; inset: 0; pointer-events: none; opacity: 0; transition: opacity 1s; }
	.rain .weather { opacity: 1; background: repeating-linear-gradient(105deg, transparent 0 18px, rgb(220 235 255 / 0.55) 18px 19px, transparent 19px 46px);
		background-size: 120px 120px; animation: fall 0.45s linear infinite; }
	.rain.heavy .weather { background-size: 80px 80px; }
	.rain .sky, .rain .ground { filter: saturate(0.6) brightness(0.8); }
	.sun .glow { opacity: 1; }
	.sun .sky { filter: saturate(1.2) hue-rotate(-12deg); }
	.sun.harsh .sky { filter: saturate(1.5) hue-rotate(-30deg) brightness(1.05); }
	.sand .weather { opacity: 1; background: repeating-linear-gradient(170deg, rgb(214 178 110 / 0.0) 0 10px, rgb(214 178 110 / 0.35) 10px 26px), rgb(214 178 110 / 0.28);
		background-size: 260px 80px; animation: blow 1.2s linear infinite; }
	.sand .sky { filter: sepia(0.6) saturate(1.3); }
	.snow .weather { opacity: 1;
		background-image: radial-gradient(circle, white 0 2px, transparent 3px), radial-gradient(circle, rgb(255 255 255 / 0.8) 0 1.5px, transparent 2.5px),
			radial-gradient(circle, rgb(255 255 255 / 0.9) 0 2.5px, transparent 3.5px);
		background-size: 71px 83px, 47px 53px, 113px 97px; background-position: 0 0, 20px 30px, 55px 12px; animation: snowfall 3s linear infinite; }
	.snow .sky, .snow .ground { filter: saturate(0.5) brightness(1.08); }
	@keyframes fall { to { background-position: -40px 120px; } }
	@keyframes blow { to { background-position: -260px 40px; } }
	@keyframes snowfall { to { background-position: 0 83px, 20px 83px, 55px 109px; } } /* one tile down: loops without a jump */
	.trick::after { content: ''; position: absolute; inset: 0; pointer-events: none; z-index: 1;
		background: repeating-linear-gradient(0deg, rgb(180 90 255 / 0.12) 0 2px, transparent 2px 40px), repeating-linear-gradient(90deg, rgb(180 90 255 / 0.12) 0 2px, transparent 2px 40px); }

	/* HUD ----------------------------------------------------------------------------------- */
	.hud { position: absolute; z-index: 2; display: grid; gap: 0.3rem; }
	.hud.them { left: 3%; top: 5%; }
	.hud.me { right: 3%; bottom: 6%; justify-items: end; }
	.conds { font-size: 0.68rem; font-weight: 700; color: white; background: rgb(18 22 34 / 0.6); padding: 0.15rem 0.45rem; border-radius: 6px; width: fit-content; }
	.field-tag { position: absolute; z-index: 2; right: 3%; top: 5%; font-size: 0.72rem; font-weight: 700; color: white;
		background: rgb(18 22 34 / 0.6); padding: 0.2rem 0.55rem; border-radius: 99px; }
	.banner { position: absolute; z-index: 3; left: 50%; top: 40%; translate: -50% -50%; pointer-events: none;
		font-size: clamp(1.2rem, 4vw, 2.2rem); font-weight: 900; color: white; letter-spacing: 0.04em; font-style: italic;
		text-shadow: 0 3px 0 rgb(0 0 0 / 0.35), 0 0 18px rgb(0 0 0 / 0.3); opacity: 0; animation: banner 1.1s ease-out; }
	@keyframes banner { 0% { opacity: 0; transform: translateX(-40%) skewX(-12deg); } 25%, 70% { opacity: 1; transform: none; } 100% { opacity: 0; transform: translateX(30%) skewX(-12deg); } }

	/* transient effects over a Pokémon ------------------------------------------------------ */
	.fx { position: absolute; inset: 0; pointer-events: none; display: grid; place-items: center; }
	.fx > * { grid-area: 1 / 1; }
	.float { z-index: 3; font-weight: 900; font-size: clamp(0.75rem, 2vw, 1.05rem); white-space: nowrap; color: white; opacity: 0;
		padding: 0.15rem 0.55rem; border-radius: 99px; background: rgb(18 22 34 / 0.82); box-shadow: 0 3px 10px rgb(0 0 0 / 0.25);
		animation: float 1.3s ease-out; }
	.float.bad { color: #ff9d8a; } .float.good { color: #7ef0a0; } .float.info { color: #ffe27a; }
	@keyframes float { 0% { opacity: 0; transform: translateY(10px) scale(0.7); } 15% { opacity: 1; transform: translateY(-10px) scale(1.1); } 75% { opacity: 1; } 100% { opacity: 0; transform: translateY(-46px); } }
	.burst { width: 40%; aspect-ratio: 1; border-radius: 50%; opacity: 0; animation: burst 0.6s ease-out 0.23s;
		background: radial-gradient(circle, white 0 12%, var(--c) 30%, transparent 62%); }
	@keyframes burst { 0% { opacity: 1; transform: scale(0.2); } 100% { opacity: 0; transform: scale(2.4); } }
	.arrows { font-size: 1.1rem; letter-spacing: -0.1em; color: #ff9b4a; text-shadow: 0 0 8px #ff6a00; opacity: 0; animation: rise 0.9s ease-out; }
	.arrows.down { color: #6ab8ff; text-shadow: 0 0 8px #1a6aff; animation-name: sink; }
	@keyframes rise { 0% { opacity: 0; transform: translateY(30px); } 30% { opacity: 1; } 100% { opacity: 0; transform: translateY(-40px); } }
	@keyframes sink { 0% { opacity: 0; transform: translateY(-40px); } 30% { opacity: 1; } 100% { opacity: 0; transform: translateY(30px); } }
	.crystal { width: 70%; aspect-ratio: 1; opacity: 0; clip-path: polygon(50% 0, 100% 40%, 80% 100%, 20% 100%, 0 40%);
		background: linear-gradient(135deg, white, var(--c) 45%, color-mix(in srgb, var(--c) 60%, black)); animation: crystal 1.2s ease-out; }
	@keyframes crystal { 0% { opacity: 0; transform: scale(0.3) rotate(-30deg); } 35% { opacity: 0.85; transform: scale(1.1); } 100% { opacity: 0; transform: scale(1.6) rotate(10deg); } }

	.caption { min-height: 2.9rem; display: flex; align-items: center; padding: 0.6rem 1rem; color: white; font-weight: 600;
		font-size: 0.95rem; background: linear-gradient(#1d2232, #141824); border-top: 3px solid #f6c445; }

	@media (prefers-reduced-motion: reduce) {
		.stage *, .stage *::before, .stage *::after { animation: none !important; transition: none !important; }
		.float, .burst, .arrows, .crystal, .banner { display: none; }
	}
	@media (max-width: 600px) {
		.stage { aspect-ratio: 4 / 3; }
		.caption { font-size: 0.85rem; min-height: 2.6rem; }
	}
</style>
