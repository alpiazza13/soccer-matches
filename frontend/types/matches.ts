// The API's shapes, taken from the generated types/api.ts (npm run gen:api). Don't write
// fields here by hand: change the backend schema and regenerate.
import type { components } from './api';

type Schemas = components['schemas'];

export type Match = Schemas['MatchSchema'];
export type Team = Schemas['TeamSchema'];
export type Competition = Schemas['CompetitionSchema'];
export type Score = Schemas['ScoreSchema'];
export type SyncStatus = Schemas['SyncStatusResponse'];
export type MatchSort = Schemas['MatchSort'];
