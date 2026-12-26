// Plays new log lines into the arena one at a time, so a turn unfolds in order.
// The poller hands over each server state with its new lines; the arena reads `scene`,
// `fx` and `caption`, and the controls wait until `busy` is false.

import { readable } from './protocol.ts';
import { typeColor } from './pokemon.ts';
import { apply, emptyScene, sceneFrom, type Fx, type Lookup, type Scene, type Who } from './scene.ts';
import type { BattleState } from './types.ts';

export type Speed = 1 | 2 | 0; // 0 = skip animations

const SPEED_KEY = 'pokeml.speed';

export class Playback {
	scene = $state<Scene>(emptyScene());
	fx = $state<Fx[]>([]);
	caption = $state('');
	/** Log lines that have played, for the text log beside the arena. */
	played = $state<string[]>([]);
	busy = $state(false);
	speed = $state<Speed>(1);

	#latest: BattleState | null = null;
	#queue: string[] = [];
	#me = 'p1';
	#nextFx = 0;
	#wake: (() => void) | null = null;
	#stopped = false;

	constructor() {
		const saved = typeof localStorage !== 'undefined' ? localStorage.getItem(SPEED_KEY) : null;
		if (saved === '0' || saved === '1' || saved === '2') this.speed = Number(saved) as Speed;
	}

	setSpeed(s: Speed) {
		this.speed = s;
		localStorage.setItem(SPEED_KEY, String(s));
		this.#wake?.(); // cut the current wait short
	}

	/** First state seen (a fresh page or a resume): show it as it is, without replaying the past. */
	start(st: BattleState) {
		this.#latest = st;
		this.#me = st.team[0]?.id.slice(0, 2) ?? 'p1';
		this.played = [...st.log];
		this.scene = sceneFrom(st);
	}

	/** A newer state and the lines that led to it. */
	push(st: BattleState) {
		this.#latest = st;
		if (st.team[0]) this.#me = st.team[0].id.slice(0, 2);
		if (!st.log.length) {
			if (!this.busy) this.scene = sceneFrom(st, this.scene); // e.g. a state change with no new lines
			return;
		}
		this.#queue.push(...st.log);
		if (!this.busy) void this.#run();
	}

	stop() {
		this.#stopped = true;
		this.#wake?.();
	}

	async #run() {
		this.busy = true;
		while (this.#queue.length && !this.#stopped) {
			const line = this.#queue.shift()!;
			this.played.push(line);
			const step = apply(this.scene, line, this.#me, this.#lookup());
			if (!step) continue;
			const text = readable(line, this.#me);
			if (text && text.kind !== 'turn') this.caption = text.text;
			if (this.speed === 0) continue;
			for (const f of step.fx) this.fx = [...this.fx.slice(-12), { ...f, id: ++this.#nextFx } as Fx];
			await this.#sleep(step.ms / this.speed);
		}
		if (this.#latest && !this.#stopped) this.scene = sceneFrom(this.#latest, this.scene);
		this.busy = false;
	}

	#sleep(ms: number) {
		return new Promise<void>((done) => {
			const t = setTimeout(finish, ms);
			function finish() {
				clearTimeout(t);
				done();
			}
			this.#wake = () => {
				this.#wake = null;
				finish();
			};
		});
	}

	#lookup(): Lookup {
		const st = this.#latest;
		return {
			mon(who: Who, species: string) {
				const list = who === 'me' ? st?.team : st?.opponent;
				return list?.find((m) => m.name === species);
			},
			move(name: string) {
				for (const m of [...(st?.team ?? []), ...(st?.opponent ?? [])])
					for (const mv of m.moves) if (mv.name === name) return mv;
				return undefined;
			},
			typeColor
		};
	}
}
