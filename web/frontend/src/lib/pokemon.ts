export const TYPE_COLORS: Record<string, string> = {
	normal: '#9a9a74', fire: '#e8742f', water: '#4f7fe8', electric: '#e3b81c', grass: '#5fae3c',
	ice: '#6cc4c4', fighting: '#b8332b', poison: '#9a3f9a', ground: '#cfa94f', flying: '#8f7fe8',
	psychic: '#e8517f', bug: '#98a91f', rock: '#b09a3a', ghost: '#6a5394', dragon: '#6a3ff0',
	dark: '#6a5446', steel: '#9a9ab8', fairy: '#e07fae', stellar: '#3fa8b8'
};

export const typeColor = (t: string | null | undefined) => (t && TYPE_COLORS[t]) || '#777';

export const STAT_NAMES: Record<string, string> = {
	atk: 'Atk', def: 'Def', spa: 'SpA', spd: 'SpD', spe: 'Spe', accuracy: 'Acc', evasion: 'Eva'
};

export const STATUS: Record<string, string> = {
	brn: 'BRN', par: 'PAR', slp: 'SLP', frz: 'FRZ', psn: 'PSN', tox: 'TOX', fnt: 'FNT'
};

/** "greattusk" or "Great Tusk" -> "Great Tusk"; ids only lose their dashes, so keep species as sent. */
export function pretty(id: string | null | undefined): string {
	if (!id) return '';
	return id
		.replace(/_/g, ' ')
		.replace(/\b([a-z])/g, (c) => c.toUpperCase());
}

/** "p1: Great Tusk" -> "Great Tusk" */
export const nick = (identifier: string) => identifier.replace(/^p\d[a-z]?: /, '');

export function hpColor(fraction: number): string {
	return fraction > 0.5 ? '#3bb26b' : fraction > 0.2 ? '#e3b81c' : '#e0533f';
}
