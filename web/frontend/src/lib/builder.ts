// The team builder's model: six Pokémon sets, their stats, and Showdown's export text.
// Sets hold display names (what the export format uses); the species id is kept for lookups.

import type { Dex, DexSpecies } from './types.ts';

export const STATS = ['hp', 'atk', 'def', 'spa', 'spd', 'spe'] as const;
export type Stat = (typeof STATS)[number];
export type Spread = Record<Stat, number>;

export const STAT_LABEL: Record<Stat, string> = { hp: 'HP', atk: 'Atk', def: 'Def', spa: 'SpA', spd: 'SpD', spe: 'Spe' };
export const MAX_EVS = 510;
export const MAX_EV = 252;
export const LEVEL = 100;

export const TYPES = [
	'normal', 'fire', 'water', 'electric', 'grass', 'ice', 'fighting', 'poison', 'ground', 'flying',
	'psychic', 'bug', 'rock', 'ghost', 'dragon', 'dark', 'steel', 'fairy', 'stellar'
];

export type MonSet = {
	species: string; // id, e.g. greattusk
	name: string; // display name, e.g. Great Tusk
	sprite: string; // Showdown sprite file name
	item: string;
	ability: string;
	tera: string; // lowercase type
	nature: string;
	moves: string[]; // four display names, '' for an empty slot
	evs: Spread;
	ivs: Spread;
};

export type Team = (MonSet | null)[];

const spread = (n: number): Spread => ({ hp: n, atk: n, def: n, spa: n, spd: n, spe: n });
export const emptyTeam = (): Team => [null, null, null, null, null, null];

/** A fresh set for a species, with a sensible starting spread for its stronger attacking stat. */
export function newSet(sp: DexSpecies, dex: Dex): MonSet {
	const physical = sp.stats.atk >= sp.stats.spa;
	const item = sp.item ? (dex.items.find((i) => i.id === sp.item)?.name ?? '') : '';
	return {
		species: sp.id,
		name: sp.name,
		sprite: sp.sprite,
		item,
		ability: dex.abilities[sp.abilities[0]]?.name ?? '',
		tera: sp.tera ?? sp.types[0],
		nature: physical ? 'Jolly' : 'Timid',
		moves: ['', '', '', ''],
		evs: { ...spread(0), [physical ? 'atk' : 'spa']: 252, spd: 4, spe: 252 },
		ivs: spread(31)
	};
}

export function natureMod(nature: string, dex: Dex, stat: Stat): number {
	const n = dex.natures.find((x) => x.name === nature);
	return n?.plus === stat ? 1.1 : n?.minus === stat ? 0.9 : 1;
}

/** The stat at level 100, as the games compute it. */
export function statValue(stat: Stat, base: number, ev: number, iv: number, mod: number): number {
	const core = Math.floor(((2 * base + iv + Math.floor(ev / 4)) * LEVEL) / 100);
	if (stat === 'hp') return base === 1 ? 1 : core + LEVEL + 10; // Shedinja always has 1 HP
	return Math.floor((core + 5) * mod);
}

export const evTotal = (evs: Spread) => STATS.reduce((sum, s) => sum + evs[s], 0);

const cap = (t: string) => t.charAt(0).toUpperCase() + t.slice(1);
export const toId = (s: string) => s.toLowerCase().replace(/[^a-z0-9]/g, '');

/** One set in Showdown's export format. */
export function exportSet(set: MonSet): string {
	const lines = [set.item ? `${set.name} @ ${set.item}` : set.name];
	if (set.ability) lines.push(`Ability: ${set.ability}`);
	if (set.tera) lines.push(`Tera Type: ${cap(set.tera)}`);
	const evs = STATS.filter((s) => set.evs[s]).map((s) => `${set.evs[s]} ${STAT_LABEL[s]}`);
	if (evs.length) lines.push(`EVs: ${evs.join(' / ')}`);
	if (set.nature) lines.push(`${set.nature} Nature`);
	const ivs = STATS.filter((s) => set.ivs[s] !== 31).map((s) => `${set.ivs[s]} ${STAT_LABEL[s]}`);
	if (ivs.length) lines.push(`IVs: ${ivs.join(' / ')}`);
	for (const m of set.moves) if (m) lines.push(`- ${m}`);
	return lines.join('\n');
}

export const exportTeam = (team: Team) =>
	team.filter((s): s is MonSet => s !== null).map(exportSet).join('\n\n') + '\n';

function readSpread(text: string, into: Spread) {
	for (const part of text.split('/')) {
		const m = part.trim().match(/^(\d+)\s+(\w+)$/);
		const stat = m && STATS.find((s) => STAT_LABEL[s].toLowerCase() === m[2].toLowerCase());
		if (m && stat) into[stat] = Number(m[1]);
	}
}

/**
 * Read Showdown export text into sets. Pokémon the builder doesn't offer are reported
 * rather than dropped silently; anything else unknown is left for the validator to judge.
 */
export function importTeam(text: string, dex: Dex): { team: Team; problems: string[] } {
	const team = emptyTeam();
	const problems: string[] = [];
	const blocks = text.replace(/\r/g, '').split(/\n\s*\n/).map((b) => b.trim()).filter(Boolean);
	let slot = 0;
	for (const block of blocks) {
		if (slot >= 6) {
			problems.push('Only the first six Pokémon were imported.');
			break;
		}
		const [head, ...rest] = block.split('\n').map((l) => l.trim());
		if (head.startsWith('===')) continue; // a team-name header from the teambuilder
		const [left, item = ''] = head.split(' @ ').map((x) => x.trim());
		// "Nickname (Species) (M)", "Species (F)" or just "Species"
		const parts = left.replace(/\s*\((M|F)\)\s*$/, '').match(/^(.*?)\s*(?:\(([^()]+)\))?$/);
		const speciesName = parts?.[2] ?? parts?.[1] ?? left;
		const sp = dex.species.find((x) => x.id === toId(speciesName));
		if (!sp) {
			problems.push(`${speciesName} isn't available in Gen 9 OU, so it was skipped.`);
			continue;
		}
		const set = newSet(sp, dex);
		set.item = item;
		set.evs = spread(0);
		set.moves = [];
		for (const line of rest) {
			if (line.startsWith('- ')) set.moves.push(line.slice(2).trim());
			else if (line.startsWith('Ability:')) set.ability = line.slice(8).trim();
			else if (line.startsWith('Tera Type:')) set.tera = line.slice(10).trim().toLowerCase();
			else if (line.startsWith('EVs:')) readSpread(line.slice(4), set.evs);
			else if (line.startsWith('IVs:')) readSpread(line.slice(4), set.ivs);
			else if (/ Nature$/.test(line)) set.nature = line.replace(/ Nature$/, '').trim();
		}
		set.moves = [...set.moves.slice(0, 4), '', '', '', ''].slice(0, 4);
		team[slot++] = set;
	}
	return { team, problems };
}

const KEY = 'pokeml.builder';
export const saved = {
	load(): Team {
		try {
			const t = JSON.parse(localStorage.getItem(KEY) ?? 'null');
			return Array.isArray(t) && t.length === 6 ? t : emptyTeam();
		} catch {
			return emptyTeam();
		}
	},
	save: (team: Team) => localStorage.setItem(KEY, JSON.stringify(team))
};
