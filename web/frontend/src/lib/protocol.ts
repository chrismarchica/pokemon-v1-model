// Turn Showdown protocol lines (https://github.com/smogon/pokemon-showdown/blob/master/sim/SIM-PROTOCOL.md)
// into sentences for the battle log. Lines it doesn't know are skipped.

export type LogLine = { text: string; kind: 'turn' | 'event' | 'minor' | 'result' };

const STATUS_TEXT: Record<string, string> = {
	brn: 'was burned', par: 'is paralyzed', slp: 'fell asleep', frz: 'was frozen solid',
	psn: 'was poisoned', tox: 'was badly poisoned'
};
const STATS: Record<string, string> = {
	atk: 'Attack', def: 'Defense', spa: 'Sp. Atk', spd: 'Sp. Def', spe: 'Speed',
	accuracy: 'accuracy', evasion: 'evasiveness'
};
const WEATHER: Record<string, string> = {
	RainDance: 'It started to rain!', SunnyDay: 'The sunlight turned harsh!',
	Sandstorm: 'A sandstorm kicked up!', Snowscape: 'It started to snow!', Snow: 'It started to snow!',
	DesolateLand: 'The sunlight turned extremely harsh!', PrimordialSea: 'A heavy rain began to fall!'
};

/** "move: Stealth Rock" -> "Stealth Rock" */
const effect = (s = '') => s.replace(/^(move|ability|item): /, '');

function percent(hp = ''): string {
	const [frac] = hp.split(' ');
	const [a, b] = frac.split('/').map(Number);
	if (!b) return frac === '0' ? '0%' : frac;
	return `${Math.round((a / b) * 100)}%`;
}

export function readable(line: string, me: string): LogLine | null {
	const p = line.split('|');
	const type = p[1];
	const from = p.find((x) => x.startsWith('[from]'));
	const source = from ? ` (${effect(from.slice(7))})` : '';

	/** "p2a: Great Tusk" -> "the opposing Great Tusk" (capitalised at the start of a sentence) */
	const who = (ident = '', start = true) => {
		const side = ident.slice(0, 2);
		const name = ident.replace(/^p\d[a-z]?: /, '');
		if (side === me || !/^p\d/.test(ident)) return name;
		return `${start ? 'The' : 'the'} opposing ${name}`;
	};
	const sideName = (s = '') => (s.startsWith(me) ? 'your side' : "the opponent's side");

	switch (type) {
		case 'turn':
			return { text: `Turn ${p[2]}`, kind: 'turn' };
		case 'move':
			return { text: `${who(p[2])} used ${p[3]}!`, kind: 'event' };
		case 'switch':
		case 'drag': {
			const name = p[2].replace(/^p\d[a-z]?: /, '');
			const text = p[2].startsWith(me) ? `Go! ${name}!` : `The opponent sent out ${name}!`;
			return { text, kind: 'event' };
		}
		case 'faint':
			return { text: `${who(p[2])} fainted!`, kind: 'event' };
		case '-damage':
			return { text: `${who(p[2])} is at ${percent(p[3])}${source}`, kind: 'minor' };
		case '-heal':
			return { text: `${who(p[2])} healed to ${percent(p[3])}${source}`, kind: 'minor' };
		case '-supereffective':
			return { text: "It's super effective!", kind: 'minor' };
		case '-resisted':
			return { text: "It's not very effective…", kind: 'minor' };
		case '-crit':
			return { text: 'A critical hit!', kind: 'minor' };
		case '-miss':
			return { text: `${who(p[2])}'s attack missed!`, kind: 'minor' };
		case '-immune':
			return { text: `It doesn't affect ${who(p[2], false)}…`, kind: 'minor' };
		case '-fail':
			return { text: 'But it failed!', kind: 'minor' };
		case '-status':
			return { text: `${who(p[2])} ${STATUS_TEXT[p[3]] ?? `got ${p[3]}`}${source}`, kind: 'minor' };
		case '-curestatus':
			return { text: `${who(p[2])} was cured of its ${p[3]}.`, kind: 'minor' };
		case '-boost':
		case '-unboost': {
			const n = Number(p[4]);
			const how = n >= 3 ? ' drastically' : n === 2 ? ' sharply' : '';
			const dir = type === '-boost' ? 'rose' : 'fell';
			return { text: `${who(p[2])}'s ${STATS[p[3]] ?? p[3]}${how} ${dir}!${source}`, kind: 'minor' };
		}
		case '-terastallize':
			return { text: `${who(p[2])} Terastallized into the ${p[3]} type!`, kind: 'event' };
		case '-weather':
			if (p.includes('[upkeep]')) return null;
			if (p[2] === 'none') return { text: 'The weather cleared.', kind: 'minor' };
			return { text: (WEATHER[p[2]] ?? `${p[2]} started.`) + source, kind: 'minor' };
		case '-fieldstart':
			return { text: `${effect(p[2])} started.`, kind: 'minor' };
		case '-fieldend':
			return { text: `${effect(p[2])} ended.`, kind: 'minor' };
		case '-sidestart':
			return { text: `${effect(p[3])} was set on ${sideName(p[2])}.`, kind: 'minor' };
		case '-sideend':
			return { text: `${effect(p[3])} was removed from ${sideName(p[2])}.`, kind: 'minor' };
		case '-enditem':
			return { text: `${who(p[2])}'s ${p[3]} is gone${source}.`, kind: 'minor' };
		case '-item':
			return { text: `${who(p[2])} has ${p[3]}${source}.`, kind: 'minor' };
		case '-ability':
			return { text: `[${who(p[2])}'s ${p[3]}]`, kind: 'minor' };
		case '-start': {
			const boost = p[3].match(/^(quarkdrive|protosynthesis)(atk|def|spa|spd|spe)$/);
			if (boost) {
				const ability = boost[1] === 'quarkdrive' ? 'Quark Drive' : 'Protosynthesis';
				return { text: `${who(p[2])}'s ${ability} boosted its ${STATS[boost[2]]}!`, kind: 'minor' };
			}
			return { text: `${who(p[2])}: ${effect(p[3])} started.`, kind: 'minor' };
		}
		case '-end':
			return { text: `${who(p[2])}: ${effect(p[3])} ended.`, kind: 'minor' };
		case '-activate':
			return { text: `${who(p[2])}: ${effect(p[3])}`, kind: 'minor' };
		case 'cant':
			return { text: `${who(p[2])} can't move (${effect(p[3])}).`, kind: 'minor' };
		case '-message':
			return { text: p[2].replace(/^(you|bot)[0-9a-f]{8}/, (m) => (m.startsWith('you') ? 'You' : 'The bot')), kind: 'event' };
		case 'win':
			return { text: p[2].startsWith('bot') ? 'The bot won the battle.' : 'You won the battle!', kind: 'result' };
		case 'tie':
			return { text: 'The battle ended in a tie.', kind: 'result' };
		default:
			return null;
	}
}
