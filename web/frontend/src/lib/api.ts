import type { BattleState, Choice, Dex, Movepool, TeamPage } from './types.ts';

export class ApiError extends Error {
	constructor(
		public status: number,
		message: string,
		public errors: string[] = []
	) {
		super(message);
	}
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
	let res: Response;
	try {
		res = await fetch(`/api/${path}`, {
			...init,
			headers: { 'Content-Type': 'application/json', ...init?.headers }
		});
	} catch {
		throw new ApiError(0, "can't reach the server");
	}
	const body = await res.json().catch(() => ({}));
	if (!res.ok) {
		// DRF validation errors come back as {field: [messages]}; ours as {detail, errors?}
		const detail = body.detail ?? Object.values(body).flat().join(' ') ?? res.statusText;
		throw new ApiError(res.status, String(detail || res.statusText), body.errors ?? []);
	}
	return body as T;
}

const post = <T>(path: string, data?: unknown) =>
	call<T>(path, { method: 'POST', body: data === undefined ? undefined : JSON.stringify(data) });

export const api = {
	teams: (offset = 0, limit = 50) => call<TeamPage>(`teams?offset=${offset}&limit=${limit}`),
	checkTeam: (team: string) => post<{ ok: boolean }>('teams/check', { team }),
	dex: () => call<Dex>('dex'),
	movepool: (species: string) => call<Movepool>(`dex/${species}`),
	start: (team: { team_id: number } | { team: string }) => post<BattleState>('battles', team),
	state: (id: string, since = 0) => call<BattleState>(`battles/${id}?since=${since}`),
	act: (id: string, decision: number, choice: Choice) =>
		post<BattleState>(`battles/${id}/action`, { decision, ...choice }),
	forfeit: (id: string) => post<BattleState>(`battles/${id}/forfeit`)
};

const KEY = 'pokeml.battle';
export const current = {
	get: () => localStorage.getItem(KEY),
	set: (id: string) => localStorage.setItem(KEY, id),
	clear: () => localStorage.removeItem(KEY)
};
