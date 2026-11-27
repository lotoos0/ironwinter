import type { components } from './schema';

export type City = components['schemas']['CityView'];
export type World = components['schemas']['WorldView'];
export type Quote = components['schemas']['Quote'];
export type LedgerEntry = components['schemas']['LedgerView'];
export type AuditEntry = components['schemas']['AuditView'];
export type MilitaryState = components['schemas']['MilitaryView'];
export type BattleSummary = components['schemas']['BattleSummary'];
export type BattleDetail = components['schemas']['BattleDetail'];
export type BattleReplay = components['schemas']['ReplayView'];
export type WorldMap = components['schemas']['MapView'];
export type Mission = components['schemas']['MissionView'];
export type MissionQuote = components['schemas']['MissionQuote'];
export type CommandResult = components['schemas']['CommandResult'];
export type Identity = { email: string; csrf: string; role: 'admin' | 'player' };
export type Envelope = { path: string; body: object; key: string };

export class ApiError extends Error {
  constructor(public code: string, public uncertain = false) { super(code); }
}

export function identityFrom(value: unknown): Identity {
  if (!value || typeof value !== 'object' || !('email' in value) || !('csrf' in value)
    || !('role' in value) || typeof value.email !== 'string' || typeof value.csrf !== 'string'
    || (value.role !== 'admin' && value.role !== 'player')) throw new ApiError('failed');
  return { email: value.email, csrf: value.csrf, role: value.role };
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  let response: Response;
  try { response = await fetch('/api/v1' + path, { ...init, signal: AbortSignal.timeout(15000) }); }
  catch { throw new ApiError('unavailable', init.method === 'POST'); }
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null);
    const code = body && typeof body === 'object' && 'detail' in body && typeof body.detail === 'string'
      ? body.detail : 'failed';
    if (response.status === 401) window.dispatchEvent(new Event('ironwinter-session-expired'));
    throw new ApiError(code, response.status >= 500 && init.method === 'POST');
  }
  try { return await response.json() as T; }
  catch { throw new ApiError('unavailable', init.method === 'POST'); }
}

export const api = {
  worlds: (offset = 0) => request<World[]>(`/worlds?offset=${offset}&limit=50`),
  city: (world: string) => request<City>(`/worlds/${world}/city`),
  military: (world: string) => request<MilitaryState>(`/worlds/${world}/military`),
  map: (world: string, size: number, x: number | null, y: number | null) => request<WorldMap>(`/worlds/${world}/map?width=${size}&height=${size}${x === null ? '' : `&x=${x}`}${y === null ? '' : `&y=${y}`}`),
  missions: (world: string, offset: number) => request<Mission[]>(`/worlds/${world}/missions?offset=${offset}&limit=25`),
  raids: (world: string, offset: number) => request<components['schemas']['RaidHistory']>(`/worlds/${world}/npc/raids?offset=${offset}&limit=25`),
  bossRewards: (world: string, offset: number) => request<components['schemas']['BossRewardView'][]>(`/worlds/${world}/npc/boss-rewards?offset=${offset}&limit=25`),
  bossClaimQuote: (world: string, army: string, reward: string) => request<MissionQuote>(`/worlds/${world}/missions/boss-claim-quote?army_id=${army}&reward_id=${reward}`),
  missionQuote: (world: string, army: string, x: number, y: number) => request<MissionQuote>(`/worlds/${world}/missions/quote?army_id=${army}&x=${x}&y=${y}`),
  expeditionQuote: (world: string, army: string, camp: string) => request<MissionQuote>(`/worlds/${world}/missions/expedition-quote?army_id=${army}&camp_id=${camp}`),
  reports: (world: string, offset: number) => request<BattleSummary[]>(`/worlds/${world}/reports?offset=${offset}&limit=25`),
  report: (world: string, battle: string) => request<BattleDetail>(`/worlds/${world}/reports/${battle}`),
  replay: (world: string, battle: string) => request<BattleReplay>(`/worlds/${world}/reports/${battle}/replay`),
  ledger: (world: string, offset: number) => request<LedgerEntry[]>(`/worlds/${world}/city/ledger?offset=${offset}&limit=25`),
  audit: (offset: number) => request<AuditEntry[]>(`/admin/audit?offset=${offset}&limit=25`),
  async command(envelope: Envelope, csrf: string): Promise<CommandResult> {
    // All automatic and explicit retries reuse the original UUID and exact payload.
    for (let attempt = 0; ; attempt++) {
      try {
        return await request<CommandResult>(envelope.path, { method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf, 'Idempotency-Key': envelope.key },
          body: JSON.stringify(envelope.body) });
      } catch (error) {
        if (attempt === 0 && error instanceof ApiError && error.uncertain) continue;
        if (attempt > 0 && error instanceof ApiError) error.uncertain = true;
        throw error;
      }
    }
  },
};
