// What the arena shows, and how each Showdown protocol line changes it.
// The arena doesn't draw the server's state directly: it replays the log one line at a time
// (see playback.svelte.ts), so a turn plays out in order. When the replay catches up, the
// scene is rebuilt from the server's state, so it can never drift from the real battle.

import type { BattleState, OwnMon, TheirMon } from './types.ts';

export type SceneMon = {
	key: string; // changes on every switch-in, so the entrance animation replays
	name: string;
	sprite: string;
	types: string[];
	level: number;
	hp: number; // 0..1
	hpText: string; // "200/341" for your own Pokémon, "" for theirs
	status: string | null;
	tera: string | null; // Tera type, once Terastallized
	fainted: boolean;
	boosts: Record<string, number>;
	item: string | null; // display name; theirs: null until revealed, "none" if it has none
	ability: string | null;
};

export type Ball = { name: string; hp: number; status: string | null; fainted: boolean; active: boolean };

export type SideScene = {
	active: SceneMon | null;
	conditions: Record<string, number>; // "Stealth Rock" -> 1, "Spikes" -> layers
	balls: Ball[];
};

export type Scene = {
	turn: number;
	weather: string | null; // display name: Rain, Sun, Sandstorm, Snow, Harsh sun, Heavy rain
	fields: string[]; // Electric Terrain, Trick Room, …
	me: SideScene;
	them: SideScene;
};

export type Who = 'me' | 'them';

/** Something for the arena to animate; `id` is unique so the same effect can play twice in a row. */
export type Fx =
	| { id: number; kind: 'attack'; who: Who; color: string; status: boolean }
	| { id: number; kind: 'hit'; who: Who; color: string }
	| { id: number; kind: 'float'; who: Who; text: string; tone: 'bad' | 'good' | 'info' }
	| { id: number; kind: 'pulse'; who: Who; color: string }
	| { id: number; kind: 'boost'; who: Who; up: boolean }
	| { id: number; kind: 'tera'; who: Who; color: string }
	| { id: number; kind: 'banner'; text: string };

/** An effect before playback numbers it. */
export type FxSpec = Fx extends infer F ? (F extends Fx ? Omit<F, 'id'> : never) : never;

/** One played line: its effects, and how long to dwell on it at 1× speed. */
export type Step = { fx: FxSpec[]; ms: number };

export const WEATHER: Record<string, string> = {
	RainDance: 'Rain', SunnyDay: 'Sun', Sandstorm: 'Sandstorm', Snowscape: 'Snow', Snow: 'Snow',
	DesolateLand: 'Harsh sun', PrimordialSea: 'Heavy rain', DeltaStream: 'Strong winds'
};

const emptySide = (): SideScene => ({ active: null, conditions: {}, balls: [] });
export const emptyScene = (): Scene => ({ turn: 0, weather: null, fields: [], me: emptySide(), them: emptySide() });

let serial = 0;
const fresh = (name: string) => `${name}#${++serial}`;

function fromOwn(m: OwnMon): SceneMon {
	return {
		key: m.id, name: m.name, sprite: m.sprite, types: m.types, level: m.level, hp: m.hp_fraction,
		hpText: m.hp != null && m.max_hp ? `${m.hp}/${m.max_hp}` : '', status: m.status,
		tera: m.terastallized ? m.tera_type : null, fainted: m.fainted, boosts: { ...m.boosts },
		item: m.item, ability: m.ability
	};
}

function fromTheirs(m: TheirMon): SceneMon {
	return {
		key: m.species, name: m.name, sprite: m.sprite, types: m.types, level: m.level, hp: m.hp_fraction,
		hpText: '', status: m.status, tera: m.terastallized ? m.tera_type : null, fainted: m.fainted,
		boosts: { ...m.boosts }, item: m.item, ability: m.ability
	};
}

const ball = (m: OwnMon | TheirMon): Ball => ({
	name: m.name, hp: m.hp_fraction, status: m.status, fainted: m.fainted, active: m.active
});

/**
 * The scene for a server state. `keep` is the scene on screen: an active Pokémon that is
 * still the same one keeps its key, so syncing doesn't replay its entrance.
 */
export function sceneFrom(st: BattleState, keep?: Scene): Scene {
	const mine = st.team.find((m) => m.active);
	const theirs = st.opponent.find((m) => m.active);
	const same = (a: SceneMon | null, b: SceneMon) => (a && a.name === b.name && !a.fainted ? a.key : b.key);
	const side = (mon: SceneMon | null, prev: SceneMon | null | undefined): SceneMon | null =>
		mon && { ...mon, key: same(prev ?? null, mon) };
	return {
		turn: st.turn,
		weather: st.field.weather[0] ?? null,
		fields: [...st.field.terrain],
		me: {
			active: st.turn > 0 ? side(mine ? fromOwn(mine) : null, keep?.me.active) : null,
			conditions: { ...st.field.your_side },
			balls: st.team.map(ball)
		},
		them: {
			active: st.turn > 0 ? side(theirs ? fromTheirs(theirs) : null, keep?.them.active) : null,
			conditions: { ...st.field.their_side },
			balls: st.opponent.map(ball)
		}
	};
}

/** "45/100 brn" -> {hp: 0.45, text: "45/100", status: "brn"}; "0 fnt" -> fainted */
export function parseHp(s = ''): { hp: number; text: string; status: string | null; fainted: boolean } {
	const [frac, cond] = s.split(' ');
	if (frac === '0' || cond === 'fnt') return { hp: 0, text: frac === '0' ? '0' : frac, status: null, fainted: true };
	const [a, b] = frac.split('/').map(Number);
	return { hp: b ? a / b : 1, text: frac, status: cond ?? null, fainted: false };
}

const sideOf = (ident: string, me: string): Who => (ident.startsWith(me) ? 'me' : 'them');
const effectName = (s = '') => s.replace(/^(move|ability|item): /, '');
const pct = (x: number) => `${Math.round(x * 100)}%`;

export type Lookup = {
	/** The API's description of a Pokémon by side and species display name (for its sprite and types). */
	mon(who: Who, species: string): OwnMon | TheirMon | undefined;
	/** A move's type and category, by display name. */
	move(name: string): { type: string | null; category: string | null } | undefined;
	typeColor(type: string | null | undefined): string;
};

/**
 * Apply one protocol line to the scene (in place) and say what to animate.
 * Lines the arena doesn't show return null and take no time.
 */
export function apply(scene: Scene, line: string, me: string, look: Lookup): Step | null {
	const p = line.split('|');
	const type = p[1];
	const from = p.some((x) => x.startsWith('[from]'));
	const who = sideOf(p[2] ?? '', me);
	const side = scene[who];
	const mon = side.active;

	switch (type) {
		case 'switch':
		case 'drag':
		case 'replace': {
			const species = p[3].split(',')[0];
			const level = Number(p[3].match(/, L(\d+)/)?.[1] ?? 100);
			const info = look.mon(who, species);
			const hp = parseHp(p[4]);
			side.active = {
				key: fresh(species), name: info?.name ?? species, sprite: info?.sprite ?? species.toLowerCase().replace(/[^a-z0-9]/g, ''),
				types: info?.types ?? [], level, hp: hp.hp, hpText: who === 'me' ? hp.text : '', status: hp.status,
				tera: null, fainted: false, boosts: {}, item: info?.item ?? null, ability: info?.ability ?? null
			};
			for (const b of side.balls) b.active = b.name === side.active.name;
			return { fx: [], ms: 900 };
		}
		case 'detailschange':
		case '-formechange': {
			if (!mon) return null;
			const info = look.mon(who, p[3].split(',')[0]);
			if (info) Object.assign(mon, { sprite: info.sprite, types: info.types });
			return { fx: [{ kind: 'pulse', who, color: '#ffffff' }], ms: 500 };
		}
		case 'move': {
			const mv = look.move(p[3]);
			const color = look.typeColor(mv?.type);
			const status = mv?.category === 'status';
			const fx: FxSpec[] = [{ kind: 'attack', who, color, status }];
			const target = p[4] ? sideOf(p[4], me) : who;
			if (!status && target !== who && !p.includes('[miss]') && !p.includes('[still]'))
				fx.push({ kind: 'hit', who: target, color });
			return { fx, ms: 750 };
		}
		case '-damage':
		case '-heal':
		case '-sethp': {
			if (!mon) return null;
			const hp = parseHp(p[3]);
			const delta = hp.hp - mon.hp;
			mon.hp = hp.hp;
			if (who === 'me') mon.hpText = hp.text;
			if (hp.status) mon.status = hp.status;
			const b = side.balls.find((x) => x.name === mon.name);
			if (b) b.hp = hp.hp;
			if (Math.abs(delta) < 0.005) return { fx: [], ms: 200 };
			const fx: FxSpec[] = [
				{ kind: 'float', who, text: `${delta > 0 ? '+' : '−'}${pct(Math.abs(delta))}`, tone: delta > 0 ? 'good' : 'bad' }
			];
			if (type === '-damage' && from) fx.push({ kind: 'pulse', who, color: '#7a5cff' });
			if (type === '-heal') fx.push({ kind: 'pulse', who, color: '#3bb26b' });
			return { fx, ms: 750 };
		}
		case 'faint': {
			if (mon) {
				mon.fainted = true;
				mon.hp = 0;
			}
			const b = side.balls.find((x) => x.name === mon?.name);
			if (b) Object.assign(b, { fainted: true, hp: 0, active: false });
			return { fx: [], ms: 1000 };
		}
		case '-status': {
			if (!mon) return null;
			mon.status = p[3];
			const b = side.balls.find((x) => x.name === mon.name);
			if (b) b.status = p[3];
			return { fx: [{ kind: 'pulse', who, color: STATUS_COLOR[p[3]] ?? '#888' }], ms: 600 };
		}
		case '-curestatus': {
			// "p1a: X" is the active Pokémon; "p1: X" is one on the bench (e.g. cured by Heal Bell)
			const benched = /^p\d: /.test(p[2]);
			const name = benched ? p[2].replace(/^p\d: /, '') : mon?.name;
			if (!benched && mon) mon.status = null;
			const b = side.balls.find((x) => x.name === name);
			if (b) b.status = null;
			return { fx: [], ms: 300 };
		}
		case '-boost':
		case '-unboost': {
			if (!mon) return null;
			const n = Number(p[4]) * (type === '-boost' ? 1 : -1);
			const v = Math.max(-6, Math.min(6, (mon.boosts[p[3]] ?? 0) + n));
			if (v) mon.boosts[p[3]] = v;
			else delete mon.boosts[p[3]];
			if (n === 0) return { fx: [], ms: 200 };
			return { fx: [{ kind: 'boost', who, up: n > 0 }], ms: 650 };
		}
		case '-setboost':
			if (mon) mon.boosts[p[3]] = Number(p[4]);
			return { fx: [{ kind: 'boost', who, up: Number(p[4]) > 0 }], ms: 650 };
		case '-clearboost':
		case '-clearnegativeboost':
			if (mon) mon.boosts = type === '-clearboost' ? {} : Object.fromEntries(Object.entries(mon.boosts).filter(([, v]) => v > 0));
			return { fx: [], ms: 300 };
		case '-clearallboost':
			for (const s of [scene.me, scene.them]) if (s.active) s.active.boosts = {};
			return { fx: [], ms: 300 };
		case '-terastallize': {
			if (!mon) return null;
			const t = p[3].toLowerCase();
			mon.tera = t;
			return { fx: [{ kind: 'tera', who, color: look.typeColor(t) }], ms: 1200 };
		}
		case '-weather': {
			if (p.includes('[upkeep]')) return { fx: [], ms: 250 };
			scene.weather = p[2] === 'none' ? null : (WEATHER[p[2]] ?? p[2]);
			return { fx: [], ms: 800 };
		}
		case '-fieldstart': {
			const f = effectName(p[2]);
			if (!scene.fields.includes(f)) scene.fields = [...scene.fields, f];
			return { fx: [], ms: 800 };
		}
		case '-fieldend': {
			const f = effectName(p[2]);
			scene.fields = scene.fields.filter((x) => x !== f);
			return { fx: [], ms: 400 };
		}
		case '-sidestart': {
			const c = effectName(p[3]);
			const most = c === 'Spikes' ? 3 : c === 'Toxic Spikes' ? 2 : 1; // layers that can stack
			side.conditions[c] = Math.min(most, (side.conditions[c] ?? 0) + 1);
			return { fx: [], ms: 700 };
		}
		case '-sideend': {
			delete side.conditions[effectName(p[3])];
			return { fx: [], ms: 400 };
		}
		case '-supereffective':
			return { fx: [{ kind: 'float', who, text: 'Super effective!', tone: 'bad' }], ms: 500 };
		case '-resisted':
			return { fx: [{ kind: 'float', who, text: 'Not very effective', tone: 'info' }], ms: 450 };
		case '-crit':
			return { fx: [{ kind: 'float', who, text: 'Critical hit!', tone: 'bad' }], ms: 500 };
		case '-immune':
			return { fx: [{ kind: 'float', who, text: 'No effect', tone: 'info' }], ms: 500 };
		case '-miss':
			return { fx: [{ kind: 'float', who: p[3] ? sideOf(p[3], me) : who, text: 'Missed!', tone: 'info' }], ms: 500 };
		case 'turn':
			scene.turn = Number(p[2]);
			return { fx: [{ kind: 'banner', text: `Turn ${p[2]}` }], ms: 600 };
		case 'win':
		case 'tie':
			return { fx: [], ms: 600 };
		default:
			return null;
	}
}

export const STATUS_COLOR: Record<string, string> = {
	brn: '#e0533f', par: '#e3b81c', slp: '#8a8a8a', frz: '#5fb7d6', psn: '#9a3f9a', tox: '#7a2f7a'
};
