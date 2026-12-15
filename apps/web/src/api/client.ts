import type { components } from './schema';

export type City = components['schemas']['CityView'];
export type World = components['schemas']['WorldView'];
export type Quote = components['schemas']['Quote'];
export type LedgerEntry = components['schemas']['LedgerView'];
export type AuditEntry = components['schemas']['AuditView'];
export type MilitaryState = components['schemas']['MilitaryView'];
export type BattleSummary = components['schemas']['BattleSummary'];
export type BattleDetail = components['schemas']['BattleDetail'];
export type CoalitionBattleDetail = components['schemas']['CoalitionBattleDetail'];
export type BattleReplay = components['schemas']['ReplayView'];
export type WorldMap = components['schemas']['MapView'];
export type Mission = components['schemas']['MissionView'];
export type MissionQuote = components['schemas']['MissionQuote'];
export type Outpost = components['schemas']['OutpostView'];
export type OutpostKind = components['schemas']['FoundOutpost']['kind'];
export type OutpostOperation = components['schemas']['OutpostOrder']['operation'];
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
  escortPermissions: (world: string, direction: 'incoming' | 'outgoing', offset: number) =>
    request<components['schemas']['EscortPermissionView'][]>(`/worlds/${world}/escorts/permissions?direction=${direction}&active_only=true&offset=${offset}&limit=25`),
  escortQuote: (world: string, army: string, convoy: string, grant: string) =>
    request<components['schemas']['EscortQuote']>(`/worlds/${world}/missions/escort-quote?army_id=${army}&convoy_mission_id=${convoy}&expected_permission_id=${grant}`),
  reinforcementPermissions: (world: string, direction: 'incoming' | 'outgoing', offset: number) =>
    request<components['schemas']['PermissionView'][]>(`/worlds/${world}/reinforcements/permissions?direction=${direction}&offset=${offset}&limit=25`),
  reinforcements: (world: string, direction: 'incoming' | 'outgoing', offset: number) =>
    request<components['schemas']['DeploymentView'][]>(`/worlds/${world}/reinforcements?direction=${direction}&offset=${offset}&limit=25`),
  reinforcementQuote: (world: string, army: string, recipient: string, permission: string, seconds: number) =>
    request<components['schemas']['ReinforcementQuote']>(`/worlds/${world}/missions/reinforcement-quote?army_id=${army}&recipient_city_id=${recipient}&expected_permission_id=${permission}&station_seconds=${seconds}`),
  formations: (world: string, offset: number, x?: number, y?: number) => request<components['schemas']['FormationSight']>(
    `/worlds/${world}/formations?width=32&height=32&offset=${offset}&limit=25${x == null || y == null ? '' : `&x=${Math.max(0, Math.min(224, x - 16))}&y=${Math.max(0, Math.min(224, y - 16))}`}`),
  interceptionQuote: (world: string, army: string, target: string, x: number, y: number, seconds: number) =>
    request<components['schemas']['InterceptionQuote']>(`/worlds/${world}/missions/interception-quote?army_id=${army}&target_mission_id=${target}&x=${x}&y=${y}&patrol_seconds=${seconds}`),
  interceptions: (world: string, direction: 'incoming' | 'outgoing', offset: number) => request<components['schemas']['InterceptionHistory'][]>(
    `/worlds/${world}/interceptions?direction=${direction}&offset=${offset}&limit=25`),
  worlds: (offset = 0) => request<World[]>(`/worlds?offset=${offset}&limit=50`),
  factions: (world: string) => request<Record<string, components['schemas']['FactionRules']>>(`/worlds/${world}/factions`),
  city: (world: string) => request<City>(`/worlds/${world}/city`),
  season: (world: string) => request<components['schemas']['SeasonView'] | null>(`/worlds/${world}/season`),
  workerHealth: () => request<components['schemas']['WorkerHealth']>('/admin/worker-health'),
  worldEventLag: (world: string) => request<components['schemas']['EventLag']>(
    `/admin/worlds/${world}/event-lag`),
  medals: (offset: number) => request<components['schemas']['MedalView'][]>(`/worlds/season/medals?offset=${offset}`),
  standings: (world: string, alliance: boolean, offset: number) =>
    request<components['schemas']['Standing'][]>(
      `/worlds/${world}/season/standings?alliance=${alliance}&offset=${offset}`),
  quests: (world: string) => request<components['schemas']['QuestView'][] >(`/worlds/${world}/quests`),
  questHistory: (world: string, offset: number) =>
    request<components['schemas']['QuestAchievement'][] >(`/worlds/${world}/quests/history?offset=${offset}`),
  protection: (world: string) => request<components['schemas']['ProtectionView']>(`/worlds/${world}/diplomacy/protection`),
  cityAttackQuote: (world: string, army: string, target: string) => request<components['schemas']['AttackQuote']>(
    `/worlds/${world}/missions/city-attack-quote?army_id=${army}&target_city_id=${target}`),
  cityAttacks: (world: string, direction: 'incoming' | 'outgoing', offset: number) => request<components['schemas']['AttackView'][]>(
    `/worlds/${world}/city-attacks?direction=${direction}&offset=${offset}&limit=25`),
  relations: (world: string, offset: number, other?: string) => request<components['schemas']['RelationView'][]>(
    `/worlds/${world}/diplomacy/relations?offset=${offset}&limit=25${other ? `&other_city_id=${other}` : ''}`),
  rail: (world: string) => request<components['schemas']['RailOverview']>(`/worlds/${world}/rail`),
  railTracks: (world: string, offset: number) => request<components['schemas']['TrackView'][]>(`/worlds/${world}/rail/tracks?scope=network&offset=${offset}&limit=100`),
  railHistory: (world: string, offset: number) => request<components['schemas']['RailJobView'][]>(`/worlds/${world}/rail/history?offset=${offset}&limit=25`),
  treasury: (world: string, before?: number) =>
    request<components['schemas']['TreasuryView']>(`/worlds/${world}/alliances/treasury?limit=10${before ? '&before=' + before : ''}`),
  attackWaves: (world: string, target: string) => request<components['schemas']['Coordination']>(
    `/worlds/${world}/alliances/waves?target_city_id=${encodeURIComponent(target)}`),
  chat: (world: string, channel: components['schemas']['Send']['channel'], before?: string) =>
    request<components['schemas']['Entry'][]>(`/worlds/${world}/chat?channel=${channel}&limit=25${before ? '&before=' + before : ''}`),
  chatFilters: (world: string) => request<components['schemas']['FilterView'][]>(`/worlds/${world}/chat/filters`),
  chatWorlds: (offset: number) => request<components['schemas']['ReportWorld'][]>(`/admin/chat/worlds?offset=${offset}`),
  chatCases: (world: string) => request<components['schemas']['Case'][]>(`/worlds/${world}/chat/moderation`),
  alliance: (world: string, offset: number) =>
    request<components['schemas']['AllianceView']>(`/worlds/${world}/alliances?offset=${offset}&limit=25`),
  railContacts: (world: string, offset: number) => request<components['schemas']['Contact'][]>(`/worlds/${world}/rail/contacts?offset=${offset}&limit=25`),
  railPermissions: (world: string, direction: 'incoming' | 'outgoing', offset: number) => request<components['schemas']['RailPermissionView'][]>(`/worlds/${world}/rail/permissions?direction=${direction}&offset=${offset}&limit=25`),
  railQuote: (world: string, repair: boolean, body: object, csrf: string) => request<components['schemas']['RailQuote']>(`/worlds/${world}/rail/${repair ? 'repair' : 'build'}-quote`,
    { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf }, body: JSON.stringify(body) }),
  research: (world: string) => request<components['schemas']['ResearchView']>(`/worlds/${world}/research`),
  commanders: (world: string) => request<components['schemas']['CommandersView']>(`/worlds/${world}/commanders`),
  captures: (world: string, direction: 'owned' | 'held', offset: number) => request<components['schemas']['CaptureView'][]>(
    `/worlds/${world}/commanders/captures?direction=${direction}&offset=${offset}&limit=25`),
  market: (world: string, resource: string, book: number, own: number, orders: number) =>
    request<components['schemas']['MarketView']>(`/worlds/${world}/market?book_offset=${book}&offer_offset=${own}&order_offset=${orders}&limit=25${resource ? `&resource=${encodeURIComponent(resource)}` : ''}`),
  tradeQuote: (world: string, order: string, army: string) =>
    request<components['schemas']['TradeQuote']>(`/worlds/${world}/market/shipment-quote?order_id=${order}&army_id=${army}`),
  military: (world: string) => request<MilitaryState>(`/worlds/${world}/military`),
  map: (world: string, size: number, x: number | null, y: number | null) => request<WorldMap>(`/worlds/${world}/map?width=${size}&height=${size}${x === null ? '' : `&x=${x}`}${y === null ? '' : `&y=${y}`}`),
  missions: (world: string, offset: number) => request<Mission[]>(`/worlds/${world}/missions?offset=${offset}&limit=25`),
  supplyPermissions: (world: string, direction: 'incoming' | 'outgoing', offset: number) =>
    request<components['schemas']['SupplyPermissionView'][]>(`/worlds/${world}/supply/permissions?direction=${direction}&offset=${offset}&limit=25`),
  supplyRecipients: (world: string, offset: number) =>
    request<components['schemas']['SupplyRecipientView'][]>(`/worlds/${world}/supply/recipients?offset=${offset}&limit=25`),
  supplyQuote: (world: string, recipient: string, army: string, goods: { food: number; fuel: number }) =>
    request<components['schemas']['SupplyQuote']>(`/worlds/${world}/missions/supply-quote?recipient_id=${recipient}&army_id=${army}&goods=${encodeURIComponent(JSON.stringify(goods))}`),
  raids: (world: string, offset: number) => request<components['schemas']['RaidHistory']>(`/worlds/${world}/npc/raids?offset=${offset}&limit=25`),
  bossRewards: (world: string, offset: number) => request<components['schemas']['BossRewardView'][]>(`/worlds/${world}/npc/boss-rewards?offset=${offset}&limit=25`),
  bossClaimQuote: (world: string, army: string, reward: string) => request<MissionQuote>(`/worlds/${world}/missions/boss-claim-quote?army_id=${army}&reward_id=${reward}`),
  missionQuote: (world: string, army: string, x: number, y: number) => request<MissionQuote>(`/worlds/${world}/missions/quote?army_id=${army}&x=${x}&y=${y}`),
  expeditionQuote: (world: string, army: string, camp: string) => request<MissionQuote>(`/worlds/${world}/missions/expedition-quote?army_id=${army}&camp_id=${camp}`),
  outposts: (world: string) => request<components['schemas']['OutpostHistory']>(`/worlds/${world}/outposts`),
  foundingQuote: (world: string, army: string, kind: OutpostKind, x: number, y: number) => request<components['schemas']['FoundQuote']>(`/worlds/${world}/outposts/founding-quote?army_id=${army}&kind=${kind}&x=${x}&y=${y}`),
  outpostOrderQuote: (world: string, army: string, post: string, operation: OutpostOperation, goods: Record<string, number>, target?: number) => request<components['schemas']['OutpostOrderQuote']>(`/worlds/${world}/outposts/order-quote?army_id=${army}&outpost_id=${post}&operation=${operation}&goods=${encodeURIComponent(JSON.stringify(goods))}${target == null ? '' : `&target_level=${target}`}`),
  reports: (world: string, offset: number) => request<BattleSummary[]>(`/worlds/${world}/reports?offset=${offset}&limit=25`),
  report: (world: string, battle: string) => request<BattleDetail | CoalitionBattleDetail>(`/worlds/${world}/reports/${battle}`),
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
