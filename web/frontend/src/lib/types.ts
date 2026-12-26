// Short names for the API's types. api-types.ts is generated: `npm run types` after the API changes.
import type { components } from './api-types.ts';

type S = components['schemas'];
export type BattleState = S['BattleState'];
export type OwnMon = S['OwnMon'];
export type TheirMon = S['TheirMon'];
export type Move = S['Move'];
export type Options = S['Options'];
export type TeamSummary = S['TeamSummary'];
export type TeamPage = S['TeamPage'];
export type Dex = S['Dex'];
export type DexSpecies = S['DexSpecies'];
export type DexMove = S['DexMove'];
export type Movepool = S['Movepool'];
export type Choice =
	| { lead: string }
	| { move: string; tera?: boolean }
	| { switch: string };
