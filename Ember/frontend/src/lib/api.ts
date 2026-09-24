/**
 * Reverie Dashboard API Client (Scheme B)
 * Proxies to api.py on :8080 for all /api/* endpoints.
 * All /api/* responses follow the standard format: { success: bool, data: T, error: string|null }
 * Auth: /api/auth/* on api.py (cookie for same-origin web, Bearer token for Capacitor).
 */

import { en } from '../locales/en'
import { authHeader, clearAuthToken, setAuthToken } from './authToken'

const BASE = import.meta.env.VITE_API_BASE ?? ''

function parseApiError(text: string, status: number): string {
  let message = text || `Request failed: ${status}`
  if (text) {
    try {
      const parsed = JSON.parse(text) as { error?: string | null }
      if (parsed?.error) message = parsed.error
    } catch {
      /* not JSON */
    }
  }
  return message
}

async function jsonFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const isFormData = init?.body instanceof FormData
  const headers: Record<string, string> = {
    ...(await authHeader()),
    ...(init?.headers as Record<string, string> || {}),
  }
  if (!isFormData) {
    headers['Content-Type'] = 'application/json'
  }
  const res = await fetch(`${BASE}${path}`, {
    credentials: 'include',
    headers,
    ...init,
  })

  const text = await res.text().catch(() => '')
  if (!res.ok) {
    throw new Error(parseApiError(text, res.status))
  }
  if (!text) return {} as T
  return JSON.parse(text) as T
}

/**
 * Wrapper for api.py endpoints.
 * Automatically unwraps { success, data, error } and throws on !success.
 */
async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const body = await jsonFetch<{ success: boolean; data: T; error: string | null }>(path, init)
  if (!body.success) {
    throw new Error(body.error || 'API returned error')
  }
  return body.data
}

// ===== Auth =====
export interface AuthStatus {
  authenticated: boolean
  setup_needed: boolean
}

export const auth = {
  status: () => apiFetch<AuthStatus>('/api/auth/status'),
  setup: async (password: string) => {
    const res = await apiFetch<{ ok: true; token?: string }>('/api/auth/setup', {
      method: 'POST',
      body: JSON.stringify({ password }),
    })
    if (res.token) await setAuthToken(res.token)
    return res
  },
  login: async (password: string) => {
    const res = await apiFetch<{ ok: true; token?: string }>('/api/auth/login', {
      method: 'POST',
      body: JSON.stringify({ password }),
    })
    if (res.token) await setAuthToken(res.token)
    return res
  },
  logout: async () => {
    await clearAuthToken()
    await apiFetch<{ ok: true }>('/api/auth/logout', { method: 'POST', body: JSON.stringify({}) })
  },
  changePassword: async (current: string, newPwd: string) => {
    const res = await apiFetch<{ ok: true; token?: string }>('/api/auth/change-password', {
      method: 'POST',
      body: JSON.stringify({ current, new: newPwd }),
    })
    if (res.token) await setAuthToken(res.token)
    return res
  },
}

// ===== Core Data =====
/** custom_scores 维度评分显示顺序（非 tags） */
export const SCORE_DIMENSIONS = [
  'interest',
  'inspiration',
  'openness',
  'certainty',
  'novelty',
] as const

export const SCORE_LABEL_KEYS: Record<string, keyof typeof en.scores> = {
  interest: 'interest',
  inspiration: 'inspiration',
  openness: 'openness',
  certainty: 'certainty',
  novelty: 'novelty',
}

const DEFAULT_SCORE_LABELS = en.scores

export interface BucketMeta {
  id: string
  name?: string
  source_type: string
  type?: string
  domain?: string[]
  created_at: string
  last_accessed: string | null
  importance: number
  valence: number
  arousal: number
  tags: string[]
  ref?: string
  pinned: boolean
  resolved: boolean
  digested?: boolean
  chunk_count?: number
  content_preview?: string
  content?: string
  custom_scores?: Record<string, number>
  parent_id?: string
  chunk_index?: number
}

export function formatImportance(importance: number): number {
  if (importance > 1) return Math.round(importance * 10) / 10
  return Math.round(importance * 10 * 10) / 10
}

export function buildCardTags(
  m: {
    domain?: string[]
    custom_scores?: Record<string, unknown>
  },
  scoreLabel: (key: string) => string = k =>
    DEFAULT_SCORE_LABELS[k as keyof typeof DEFAULT_SCORE_LABELS] ?? k,
): string[] {
  const domain = Array.isArray(m.domain) ? m.domain : []
  const scores = m.custom_scores || {}
  const scoreTags = Object.entries(scores)
    .filter(([k, v]) => typeof v === 'number' && v > 0.5 && SCORE_LABEL_KEYS[k])
    .sort((a, b) => (b[1] as number) - (a[1] as number))
    .slice(0, 2)
    .map(([k]) => scoreLabel(k))
  return [...domain.slice(0, 2), ...scoreTags].slice(0, 4)
}

export interface BucketDetail extends BucketMeta {
  content: string
  relations?: Array<{ target_id: string; reason: string }>
}

/** Raw item from GET /api/memories before BucketMeta mapping */
export interface RawMemoryItem {
  id?: string
  name?: string
  type?: string
  domain?: string[]
  last_active?: string
  importance?: number
  valence?: number
  arousal?: number
  tags?: string[]
  ref?: string
  pinned?: boolean
  resolved?: boolean
  digested?: boolean
  chunk_count?: number
  content_preview?: string
  content?: string
  custom_scores?: Record<string, number>
  parent_id?: string
  chunk_index?: number
}

/** Paginated list from GET /api/memories */
export interface MemoriesListResponse {
  items: RawMemoryItem[]
  next_cursor: string | null
  has_more: boolean
  total: number
}

/** Full detail from GET /api/memories/{id} */
export interface MemoryDetailResponse {
  id: string
  name?: string
  domain?: string[]
  type?: string
  valence?: number
  arousal?: number
  importance?: number
  pinned?: boolean
  resolved?: boolean
  digested?: boolean
  last_active?: string
  created?: string
  activation_count?: number
  custom_scores?: Record<string, number>
  source?: string
  content: string
  content_preview?: string
  tags?: string[]
  ref?: string
  parent_id?: string
  chunk_index?: number
  chunk_count?: number
  mode?: string
  relations?: Array<{ target_id: string; name: string; reason?: string }>
}

export interface BreathRequestPayload {
  query?: string
  domain?: string | string[]
  top_k?: number
  use_context?: boolean
}

export interface BreathResponse {
  mode: 'surfacing' | 'search' | string
  query?: string
  hits: BreathHit[]
  /** Legacy alias used by some clients */
  results?: BreathHit[]
}

export interface BreathDebugScoreBreakdown {
  topic: number
  emotion: number
  time: number
  importance: number
}

export interface BreathDebugResult {
  id: string
  name: string
  domain?: string[]
  type?: string
  resolved?: boolean
  pinned?: boolean
  scores: BreathDebugScoreBreakdown
  weights?: Record<string, number>
  raw_total: number
  normalized: number
  passed_threshold: boolean
}

export interface BreathDebugResponse {
  query: string
  valence?: number | null
  arousal?: number | null
  weights?: Record<string, number>
  threshold?: number
  total_candidates?: number
  passed_count?: number
  results: BreathDebugResult[]
}

export interface CreateMemoryPayload {
  content: string
  name?: string
  domain?: string[] | string
  importance?: number
  pinned?: boolean
  feel?: boolean
  valence?: number
  arousal?: number
  tags?: string[] | string
  source?: string
  custom_scores?: Record<string, number>
  mode?: string
}

export interface CreateMemoryResponse {
  bucket_id: string
  status: string
}

export interface IngestPayload {
  content: string
  source_url?: string
  domain?: string | string[]
  custom_scores?: Record<string, number>
  importance?: number
  valence?: number
  arousal?: number
}

export interface IngestResponse {
  status: string
  bucket_id?: string
  error?: string
}

export interface TracePayload {
  bucket_id?: string
  delete?: boolean
  name?: string
  content?: string
  domain?: string[] | string
  valence?: number
  arousal?: number
  importance?: number
  tags?: string[] | string
  ref?: string
  resolved?: number | boolean
  pinned?: number | boolean
  digested?: number | boolean
}

export interface TraceResponse {
  status: string
  bucket_id?: string
  changed_fields?: string[]
  message?: string
}

export interface WanderResponse {
  // v2 compat
  seed_ids?: string[]
  hits?: BreathHit[]
  message?: string
  // v3
  seedIds?: string[]
  seeds?: WanderSeed[]
  strategy?: string
  multiHop?: boolean
  hopsUsed?: number
}

export interface WanderSeed {
  itemId: string
  itemType: string
  title: string
  category: string
  interest: number
  daysIdle: number
}

export interface WanderHitV3 {
  itemId: string
  itemType: string
  title: string
  similarity: number
  category: string
  excerpt: string
  keywords: string[]
}

export interface ActivationNode {
  itemId: string
  itemType: string
  title: string
  activation: number
  hops: number
  sourcePaths: string[]
  isSeed: boolean
  category: string
}

export interface ActivationResult {
  seeds: string[]
  activated: ActivationNode[]
  totalNodes: number
  maxHops: number
  decayFactor: number
  adaptiveDecay: boolean
  effectiveDecay: number
  edgeCounts: Record<string, number>
  diversityReranked: boolean
}

export interface MergedHitV3 {
  itemId: string
  itemType: string
  title: string
  category: string
  retrievalScore: number
  activation: number
  activationHops: number
  isSeed: boolean
  finalScore: number
  source: string
  excerpt: string
}

export interface UnifiedWanderResult {
  wander: WanderResponse
  activation: ActivationResult
  merged: MergedHitV3[]
}

export interface SleepBridgeV3 {
  cardAId: string
  cardBId: string
  cardATitle: string
  cardBTitle: string
  similarity: number
  timeGapDays: number
  sharedKeywords: string[]
}

export interface SleepBridgeResponse {
  bridges: SleepBridgeV3[]
  totalBridges: number
  cardsScanned: number
  cardsWithEmbedding: number
  minCosine: number
  maxBridges: number
  dryRun: boolean
  message: string
}

export interface SleepResponse {
  result?: string
  dry_run?: boolean
  message?: string
  // v3
  bridges?: SleepBridgeV3[]
  totalBridges?: number
}

export interface RecallResponse {
  mode: string
  hits: BreathHit[]
  count: number
}

export interface DeleteMemoryResponse {
  status: string
  bucket_id: string
}

export interface RuntimeConfig {
  dehydration?: {
    model?: string
    base_url?: string
    api_key_masked?: string
    api_key_configured?: boolean
    max_tokens?: number
    temperature?: number
  }
  embedding?: {
    enabled?: boolean
    model?: string
    base_url?: string
    api_key_masked?: string
    api_key_configured?: boolean
  }
  decay?: {
    lambda?: number
    threshold?: number
    check_interval_hours?: number
    archive_threshold?: number
  }
  llm_providers?: Record<string, { label?: string; base_url?: string; models?: string[] }>
  llm_roles?: { chat?: { provider?: string; model?: string } }
}

export interface ConfigUpdatePayload {
  dehydration?: {
    model?: string
    base_url?: string
    api_key?: string
    max_tokens?: number
    temperature?: number
  }
  embedding?: {
    enabled?: boolean
    model?: string
    base_url?: string
    api_key?: string
  }
  decay?: Record<string, unknown>
}

export interface ConfigUpdateResponse {
  updated?: string[]
  error?: string
  decay?: { from?: unknown; to?: unknown }
}

export interface ContextBudgetSettings {
  memory_share: number
  surface_tier: number
  surface_max_items: number
  compress_strength: number
  per_item_max_tokens: number
  total_budget: number
  total_budget_resolved: number
  memory_budget_resolved: number
  memory_budget_soft_cap?: number
  min_retrieval_score: number
  max_per_message: number
  presets: string[]
  last_applied_preset?: string | null
}

export interface ConflictReportEntry {
  type?: string
  entity_key?: string
  score?: number
  status?: string
  reason?: string
  refs?: Array<{ card_id?: string; span?: string }>
}

export interface ConflictReport {
  entries?: ConflictReportEntry[]
  generated_at?: string
}

// Map api.py /api/memories item → shape the current UI expects (BucketMeta-like)
export function mapMemoryToBucketMeta(m: RawMemoryItem | null | undefined): BucketMeta {
  if (!m || typeof m !== 'object') {
    return {
      id: 'unknown-' + Math.random().toString(36).slice(2),
      source_type: 'dynamic',
      created_at: new Date().toISOString(),
      last_accessed: null,
      importance: 0.5,
      valence: 0,
      arousal: 0,
      tags: [],
      pinned: false,
      resolved: false,
    }
  }
  return {
    id: String(m.id ?? 'unknown-' + Math.random().toString(36).slice(2)),
    name: m.name || undefined,
    source_type: m.type || 'dynamic',
    type: m.type || 'dynamic',
    domain: Array.isArray(m.domain) ? m.domain : [],
    created_at: m.last_active || new Date().toISOString(),
    last_accessed: m.last_active || null,
    importance: typeof m.importance === 'number' ? m.importance : 0.5,
    valence: typeof m.valence === 'number' ? m.valence : 0,
    arousal: typeof m.arousal === 'number' ? m.arousal : 0,
    tags: Array.isArray(m.tags) && m.tags.length > 0
      ? m.tags.map(String)
      : buildCardTags(m),
    ref: m.ref ? String(m.ref) : undefined,
    pinned: !!m.pinned,
    resolved: !!m.resolved,
    digested: !!m.digested,
    chunk_count: m.chunk_count,
    content_preview: m.content_preview || undefined,
    content: m.content,
    custom_scores: m.custom_scores || {},
    parent_id: m.parent_id,
    chunk_index: m.chunk_index,
  }
}

export const api = {
  // System (api.py standard wrapper)
  status: () => apiFetch<SystemStatus>('/api/status'),
  // NOTE: uses the new /api/memories endpoint + auto-unwrap + shape mapping
  // (no more legacy /api/buckets special handling)
  buckets: async (): Promise<BucketMeta[]> => {
    try {
      const allItems: RawMemoryItem[] = []
      let cursor: string | null = null
      for (;;) {
        const qs = new URLSearchParams({
          limit: '100',
          include_archive: 'false',
        })
        if (cursor) qs.set('cursor', cursor)
        const raw = await apiFetch<MemoriesListResponse | RawMemoryItem[]>(
          `/api/memories?${qs.toString()}`
        )
        if (Array.isArray(raw)) {
          allItems.push(...raw)
          break
        }
        const page = raw as MemoriesListResponse
        if (Array.isArray(page.items)) {
          allItems.push(...page.items)
        }
        if (!page.has_more || !page.next_cursor) break
        cursor = page.next_cursor
      }
      return allItems.map(mapMemoryToBucketMeta)
    } catch (e) {
      console.error('[api] buckets fetch failed:', e)
      return []
    }
  },

  // Full detail (for modal) - includes "content" + chunk info
  getMemory: (id: string) => apiFetch<MemoryDetailResponse>(`/api/memories/${encodeURIComponent(id)}`),
  bucket: (id: string) => apiFetch<BucketDetail>(`/api/memories/${encodeURIComponent(id)}`), // may need adjustment later
  search: (query: string) => apiFetch<BreathResponse>(`/api/breath?q=${encodeURIComponent(query)}`), // example

  // Config & host vault
  getConfig: () => apiFetch<RuntimeConfig>('/api/config'),
  updateConfig: (payload: ConfigUpdatePayload) => apiFetch<ConfigUpdateResponse>('/api/config', {
    method: 'POST',
    body: JSON.stringify(payload),
  }),
  updateEmbeddingEnabled: (enabled: boolean) =>
    apiFetch<{ enabled: boolean }>('/api/config/embedding-enabled', {
      method: 'PATCH',
      body: JSON.stringify({ enabled }),
    }),

  surfacingSettings: () => apiFetch<SurfacingSettings>('/api/surfacing/settings'),
  updateSurfacingSettings: (payload: Partial<SurfacingSettings>) =>
    apiFetch<SurfacingSettings>('/api/surfacing/settings', {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),

  chainsSettings: () => apiFetch<ChainsSettings>('/api/chains/settings'),
  updateChainsSettings: (payload: Partial<ChainsSettings>) =>
    apiFetch<ChainsSettings>('/api/chains/settings', {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),

  getContextBudgetSettings: () =>
    apiFetch<ContextBudgetSettings>('/api/context/budget/settings'),
  patchContextBudgetSettings: (payload: Partial<ContextBudgetSettings>) =>
    apiFetch<ContextBudgetSettings>('/api/context/budget/settings', {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  applyContextPreset: (presetName: string) =>
    apiFetch<{ preset: string; applied_keys: string[] }>(`/api/context/preset/${encodeURIComponent(presetName)}`, {
      method: 'POST',
    }),

  getConflictReport: () => apiFetch<ConflictReport>('/api/conflicts/report'),

  confirmFact: (payload: {
    session_id: string
    refs: Array<{ card_id?: string }>
    conclusion: string
    preferred_ref?: { card_id?: string }
  }) =>
    apiFetch<{ status: string }>('/api/facts/confirm', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  previewContextPreset: (presetName: string) =>
    apiFetch<{ preset: string; changes: Array<{ key: string; from: unknown; to: unknown }> }>(
      `/api/context/preset/${encodeURIComponent(presetName)}/preview`,
    ),

  getContextBudgetUsage: () =>
    apiFetch<{
      recent: Array<Record<string, unknown>>
      count: number
      avg_final_tokens: number
      avg_share_pct: number
    }>('/api/context/budget/usage'),

  memoryMatchSettings: () => apiFetch<MemoryMatchSettings>('/api/memory-match/settings'),
  updateMemoryMatchSettings: (payload: Partial<MemoryMatchSettings>) =>
    apiFetch<MemoryMatchSettings>('/api/memory-match/settings', {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),

  queryMemories: (keyword: string, opts?: {
    limit?: number
    match_mode?: 'fuzzy' | 'exact'
    semantic?: boolean
    timeoutMs?: number
  }) => {
    const params = new URLSearchParams({ keyword })
    if (opts?.limit) params.set('limit', String(opts.limit))
    if (opts?.match_mode) params.set('match_mode', opts.match_mode)
    if (opts?.semantic === false) params.set('semantic', 'false')
    const req = apiFetch<MemoryQueryResponse>(`/api/query?${params.toString()}`)
    const timeoutMs = opts?.timeoutMs ?? 90000
    return Promise.race([
      req,
      new Promise<MemoryQueryResponse>((_, reject) => {
        setTimeout(() => reject(new Error('search timeout')), timeoutMs)
      }),
    ])
  },

  network: () => apiFetch<NetworkGraphResponse>('/api/network'),
  breathDebug: (q?: string) =>
    apiFetch<BreathDebugResponse>(`/api/breath-debug${q ? `?q=${encodeURIComponent(q)}` : ''}`),

  // Create memory (New Memory Modal)
  createMemory: (payload: CreateMemoryPayload) =>
    apiFetch<CreateMemoryResponse>('/api/memories', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  // Breath / search (for Search & Emerge + Breath Debug tabs)
  breath: (payload: Partial<BreathRequestPayload>) =>
    apiFetch<BreathResponse>('/api/breath', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  // Ingest (Import & Review tab)
  ingest: (payload: IngestPayload) =>
    apiFetch<IngestResponse>('/api/ingest', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  // Demo seed (test / debug)
  demoStatus: () => apiFetch<DemoStatus>('/api/demo/status'),
  demoSeed: (force = false) =>
    apiFetch<DemoSeedResult>('/api/demo/seed', {
      method: 'POST',
      body: JSON.stringify({ force }),
    }),
  demoClear: () =>
    apiFetch<DemoClearResult>('/api/demo/clear', { method: 'POST' }),
  labStatus: () => apiFetch<LabStatus>('/api/lab/status'),
  labWipe: () =>
    apiFetch<LabWipeResult>('/api/lab/wipe', {
      method: 'POST',
      body: JSON.stringify({ confirm: 'wipe' }),
    }),

  // ===== Test Console (new Phase X tools) =====
  // Full POST variants for advanced tools
  wander: (payload: { top_k?: number; force_noise?: boolean; strategy?: string; multi_hop?: boolean; context_query?: string } = {}) =>
    apiFetch<WanderResponse>('/api/wander', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  sleep: (payload: { dry_run?: boolean } = { dry_run: true }) =>
    apiFetch<SleepResponse>('/api/sleep', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  sleepBridges: (payload: { min_cosine?: number; top_k?: number; max_bridges?: number } = {}) =>
    apiFetch<SleepBridgeResponse>('/api/sleep/bridges', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  spread: (payload: { seed_ids?: string[] } = {}) =>
    apiFetch<ActivationResult>('/api/spread', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  wanderSpread: (payload: { top_k?: number; strategy?: string } = {}) =>
    apiFetch<UnifiedWanderResult>('/api/wander/spread', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  spreadWander: (payload: { seed_ids?: string[]; top_k?: number; cold_degree_pctile?: number; cold_activation_max?: number } = {}) =>
    apiFetch<{ activation: ActivationResult; coldSpots: string[]; wanderHits: WanderHitV3[] }>('/api/spread/wander', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  trace: (payload: TracePayload) =>
    apiFetch<TraceResponse>('/api/trace', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  deleteMemory: (id: string) =>
    apiFetch<DeleteMemoryResponse>(`/api/memories/${encodeURIComponent(id)}`, {
      method: 'DELETE',
    }),
  getSession: () => apiFetch<SessionState>('/api/session'),
  updateSession: (payload: { mode?: string; increment?: number; tick?: number }) =>
    apiFetch<SessionState>('/api/session', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  tick: (n: number = 1) =>
    apiFetch<SessionState>('/api/tick', {
      method: 'POST',
      body: JSON.stringify({ n }),
    }),
  recall: (limit?: number) =>
    apiFetch<RecallResponse>(`/api/recall${limit ? `?limit=${limit}` : ''}`),

  getHostVault: () => apiFetch<HostVaultInfo>('/api/host-vault'),
  setHostVault: (value: string) =>
    apiFetch<HostVaultInfo>('/api/host-vault', {
      method: 'POST',
      body: JSON.stringify({ value }),
    }),

  ingestPending: () => apiFetch<{ items: PendingIngestItem[]; total: number }>('/api/ingest/pending'),
  ingestApprove: (id: string) =>
    apiFetch<{ status: string; bucket_id: string }>(`/api/ingest/approve/${encodeURIComponent(id)}`, {
      method: 'POST',
      body: JSON.stringify({}),
    }),
  ingestReject: (id: string) =>
    apiFetch<{ status: string; bucket_id: string }>(`/api/ingest/reject/${encodeURIComponent(id)}`, {
      method: 'POST',
      body: JSON.stringify({}),
    }),

  listConversations: () =>
    apiFetch<{ conversations: ConversationSummary[] }>('/api/conversations'),

  searchConversations: (q: string) =>
    apiFetch<{ conversations: ConversationSummary[] }>(
      `/api/conversations/search?q=${encodeURIComponent(q)}`
    ),

  createConversation: (opts?: {
    title?: string
    memoryGroupIds?: string[]
    mode?: 'chat' | 'project'
    projectId?: string
  }) =>
    apiFetch<ConversationDetail>('/api/conversations', {
      method: 'POST',
      body: JSON.stringify({
        ...(opts?.title ? { title: opts.title } : {}),
        ...(opts?.memoryGroupIds?.length
          ? { memory_group_ids: opts.memoryGroupIds }
          : {}),
        ...(opts?.mode ? { mode: opts.mode } : {}),
        ...(opts?.projectId ? { project_id: opts.projectId } : {}),
      }),
    }),

  listMemoryGroups: (opts?: { collection?: string }) => {
    const qs = opts?.collection
      ? `?collection=${encodeURIComponent(opts.collection)}`
      : ''
    return apiFetch<{ groups: MemoryGroupSummary[] }>(`/api/memory-groups${qs}`)
  },

  patchGroupCollection: (groupId: string, collection: string) =>
    apiFetch<{ memory_group: MemoryGroupSummary }>(
      `/api/memory-groups/${encodeURIComponent(groupId)}`,
      {
        method: 'PATCH',
        body: JSON.stringify({ collection }),
      },
    ),

  getDefaultLiveGroup: () =>
    apiFetch<MemoryGroupSummary>('/api/memory-groups/default-live'),

  getMemoryGroupVault: (groupId: string) =>
    apiFetch<MemoryGroupVault>(
      `/api/memory-groups/${encodeURIComponent(groupId)}/vault`,
    ),

  getMemoryGroupContinuation: (groupId: string) =>
    apiFetch<MemoryGroupContinuation>(
      `/api/memory-groups/${encodeURIComponent(groupId)}/continuation`,
    ),

  listMemoryChains: (groupId?: string) =>
    apiFetch<{ chains: MemoryChainSummary[] }>(
      groupId
        ? `/api/memory-chains?group_id=${encodeURIComponent(groupId)}`
        : '/api/memory-chains',
    ),

  listMemorySegments: (groupId?: string) =>
    apiFetch<{ segments: MemorySegmentSummary[] }>(
      groupId
        ? `/api/memory-segments?group_id=${encodeURIComponent(groupId)}`
        : '/api/memory-segments',
    ),

  importConversation: (payload: ImportConversationPayload) =>
    apiFetch<ImportConversationResult>('/api/import/conversation', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  batchImport: (payload: { dir_path: string; apply_slice?: boolean; collection?: string }) =>
    apiFetch<BatchImportResult>('/api/import/batch', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  batchUpload: (formData: FormData) =>
    apiFetch<BatchImportResult>('/api/import/batch/upload', {
      method: 'POST',
      body: formData,
      headers: {},  // let browser set Content-Type with boundary
    }),

  updateGroupStyleProfile: (groupId: string, toneAnchor: string) =>
    apiFetch<{ memory_group?: MemoryGroupSummary; style_profile?: StyleProfile | null }>(
      `/api/memory-groups/${encodeURIComponent(groupId)}/style-profile`,
      {
        method: 'PATCH',
        body: JSON.stringify({ tone_anchor: toneAnchor, manual: true }),
      },
    ),

  createMemoryGroup: (payload: {
    label?: string
    source_kind?: string
    source_ref?: string
    collection?: string
  }) =>
    apiFetch<{ memory_group: MemoryGroupSummary }>('/api/memory-groups', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  calibrateGroupStyle: (
    groupId: string,
    text?: string,
    opts?: {
      mode?: 'auto' | 'dialogue' | 'corpus'
      personaSpeaker?: string
      strategy?: 'fresh' | 'continue'
    },
  ) =>
    apiFetch<{
      memory_group?: MemoryGroupSummary
      style_profile?: StyleProfile | null
  calibration?: StyleCalibration | null
  exemplars?: string[]
  calibration_history?: CalibrationHistoryEntry[]
}>(
      `/api/memory-groups/${encodeURIComponent(groupId)}/style-profile/calibrate`,
      {
        method: 'POST',
        body: JSON.stringify({
          ...(text?.trim() ? { text } : {}),
          ...(opts?.mode && opts.mode !== 'auto' ? { mode: opts.mode } : {}),
          ...(opts?.personaSpeaker ? { persona_speaker: opts.personaSpeaker } : {}),
          ...(opts?.strategy ? { strategy: opts.strategy } : {}),
        }),
      },
    ),

  previewPersonaSample: (
    text: string,
    opts?: { mode?: 'auto' | 'dialogue' | 'corpus'; personaSpeaker?: string },
  ) =>
    apiFetch<PersonaSamplePreview>(
      '/api/persona/sample-preview',
      {
        method: 'POST',
        body: JSON.stringify({
          text,
          ...(opts?.mode ? { mode: opts.mode } : {}),
          ...(opts?.personaSpeaker ? { persona_speaker: opts.personaSpeaker } : {}),
        }),
      },
    ),

  applyGroupStyle: (groupId: string, action: 'apply' | 'reject' = 'apply') =>
    apiFetch<{
      memory_group?: MemoryGroupSummary
      style_profile?: StyleProfile | null
      action?: string
    }>(
      `/api/memory-groups/${encodeURIComponent(groupId)}/style-profile/apply`,
      {
        method: 'POST',
        body: JSON.stringify({ action }),
      },
    ),

  getMemoryGroupPersona: (groupId: string) =>
    apiFetch<{ persona: PersonaAnchorInfo; group_id: string }>(
      `/api/memory-groups/${encodeURIComponent(groupId)}/persona`,
    ),

  getConversationPersona: (conversationId: string) =>
    apiFetch<{ persona: PersonaAnchorInfo; conversation_id: string }>(
      `/api/conversations/${encodeURIComponent(conversationId)}/persona`,
    ),

  clearGroupImportedChain: (groupId: string) =>
    apiFetch<{
      memory_group_id: string
      deleted_chain_ids: string[]
      deleted_card_ids?: string[]
      deleted_card_count?: number
      message?: string
    }>(`/api/memory-groups/${encodeURIComponent(groupId)}/imported-chain`, {
      method: 'DELETE',
    }),

  sliceChain: (chainId: string, useCache = false) =>
    apiFetch<ImportConversationResult>(
      `/api/chains/${encodeURIComponent(chainId)}/slice`,
      {
        method: 'POST',
        body: JSON.stringify({ use_cache: useCache }),
      },
    ),

  sliceBackfill: (groupId?: string, statuses?: string[]) =>
    apiFetch<SliceBackfillResult>('/api/import/slice/backfill', {
      method: 'POST',
      body: JSON.stringify({
        ...(groupId ? { group_id: groupId } : {}),
        ...(statuses?.length ? { statuses } : {}),
      }),
    }),

  createSeededConversationFromSegments: (segmentGroups: string[], title?: string) =>
    apiFetch<ConversationDetail>('/api/conversations', {
      method: 'POST',
      body: JSON.stringify({
        segment_groups: segmentGroups,
        ...(title ? { title } : {}),
      }),
    }),

  listCards: () =>
    apiFetch<{ cards: MemoryCardSummary[] }>('/api/cards'),

  getCard: (cardId: string) =>
    apiFetch<{ card: MemoryCardDetail }>(
      `/api/cards/${encodeURIComponent(cardId)}`,
    ),

  getConversation: (id: string) =>
    apiFetch<ConversationDetail>(`/api/conversations/${encodeURIComponent(id)}`),

  deleteConversation: (id: string) =>
    apiFetch<{ status: string }>(`/api/conversations/${encodeURIComponent(id)}`, {
      method: 'DELETE',
    }),

  patchConversation: (
    id: string,
    payload: Partial<ChatSettings> & {
      title?: string
      mode?: 'chat' | 'project'
      project_id?: string
    },
  ) =>
    apiFetch<ConversationDetail>(`/api/conversations/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),

  listProjects: () =>
    apiFetch<{ projects: ProjectSummary[] }>('/api/projects'),

  getProjectChangelog: (
    projectId: string,
    opts?: { path?: string; limit?: number },
  ) => {
    const q = new URLSearchParams()
    if (opts?.path) q.set('path', opts.path)
    if (opts?.limit != null) q.set('limit', String(opts.limit))
    const qs = q.toString()
    return apiFetch<{
      project_id: string
      path: string | null
      entries: VersionLogEntry[]
      total: number
    }>(
      `/api/projects/${encodeURIComponent(projectId)}/changelog${qs ? `?${qs}` : ''}`,
    )
  },

  createProject: (opts: { path: string; name?: string; id?: string }) =>
    apiFetch<ProjectSummary>('/api/projects', {
      method: 'POST',
      body: JSON.stringify({
        path: opts.path,
        ...(opts.name ? { name: opts.name } : {}),
        ...(opts.id ? { id: opts.id } : {}),
      }),
    }),

  clearConversation: (id: string) =>
    apiFetch<ConversationDetail>(
      `/api/conversations/${encodeURIComponent(id)}/clear`,
      { method: 'POST', body: JSON.stringify({}) },
    ),

  uploadAttachment: async (conversationId: string, file: File): Promise<ChatAttachment> => {
    const form = new FormData()
    form.append('file', file)
    const res = await fetch(
      `${BASE}/api/conversations/${encodeURIComponent(conversationId)}/attachments`,
      {
        method: 'POST',
        credentials: 'include',
        headers: await authHeader(),
        body: form,
      },
    )
    if (!res.ok) {
      const text = await res.text().catch(() => '')
      throw new Error(text || `Upload failed: ${res.status}`)
    }
    const body = await res.json() as { success: boolean; data: ChatAttachment; error: string | null }
    if (!body.success) throw new Error(body.error || 'Upload failed')
    return body.data
  },

  sendMessageStream: async (
    conversationId: string,
    content: string,
    settings: ChatSettings,
    onEvent: (ev: ChatStreamEvent) => void,
    signal?: AbortSignal,
    attachmentIds?: string[],
  ) => {
    const res = await fetch(
      `${BASE}/api/conversations/${encodeURIComponent(conversationId)}/messages`,
      {
        method: 'POST',
        credentials: 'include',
        headers: {
          'Content-Type': 'application/json',
          Accept: 'text/event-stream',
          ...(await authHeader()),
        },
        body: JSON.stringify({
          content,
          ...settings,
          client_message_id: crypto.randomUUID(),
          attachment_ids: attachmentIds?.length ? attachmentIds : undefined,
        }),
        signal,
      },
    )
    if (!res.ok) {
      const text = await res.text().catch(() => '')
      throw new Error(text || `Request failed: ${res.status}`)
    }
    const reader = res.body?.getReader()
    if (!reader) throw new Error('Streaming not supported')

    const decoder = new TextDecoder()
    let buffer = ''

    const dispatchBufferedEvents = (forceFlush = false) => {
      let pending = buffer
      if (forceFlush && pending.trim()) {
        pending += '\n\n'
      }
      const parts = pending.split('\n\n')
      buffer = forceFlush ? '' : (parts.pop() || '')
      for (const part of parts) {
        for (const line of part.split('\n')) {
          if (line.startsWith('data: ')) {
            try {
              onEvent(JSON.parse(line.slice(6).trim()) as ChatStreamEvent)
            } catch {
              /* ignore malformed chunk */
            }
          }
        }
      }
    }

    while (true) {
      const { done, value } = await reader.read()
      if (value) {
        buffer += decoder.decode(value, { stream: true })
        dispatchBufferedEvents()
      }
      if (done) {
        buffer += decoder.decode()
        dispatchBufferedEvents(true)
        break
      }
    }
  },

  confirmToolMarkup: (
    conversationId: string,
    opts: { confirm_id: string; accept: boolean },
  ) =>
    apiFetch<{
      accepted: boolean
      message_id?: string
      content?: string
      tool_actions?: ChatToolAction[]
      trace?: ChatTracePart[]
      message?: ChatMessage
    }>(
      `/api/conversations/${encodeURIComponent(conversationId)}/tool-markup-confirm`,
      {
        method: 'POST',
        body: JSON.stringify({
          confirm_id: opts.confirm_id,
          accept: opts.accept,
        }),
      },
    ),
}

export interface NetworkNode {
  id: string
  name: string
  type: string
  category?: string
  score: number
  pinned?: boolean
  resolved?: boolean
  has_embedding?: boolean
}

export type NetworkEdgeKind =
  | 'similarity'
  | 'relation'
  | 'both'
  | 'chain_next'
  | 'segment'
  | 'source_shared'
  | 'sequence'

export interface NetworkEdge {
  source: string
  target: string
  similarity: number
  raw_similarity?: number | null
  kind?: NetworkEdgeKind
}

export interface SurfacingSettings {
  auto_surface_on_message: boolean
}

export interface ChainsSettings {
  enabled: boolean
  extraction_sort: 'narrative' | 'timeline' | 'by_topic'
  timeline_max_nodes: number
  timeline_max_chars: number
}

export interface MemoryMatchSettings {
  default_mode: 'fuzzy' | 'exact'
  semantic_associations: boolean
  use_static_associations: boolean
  semantic_min_cosine: number
}

export interface MemoryQueryHit {
  id: string
  title?: string
  name?: string
  timestamp?: string
  chain_id?: string | null
  node_index?: number | null
  summary?: string
  content_preview?: string
  score?: number
  retrieval_score?: number
  match_mode?: string
  source?: string
  topics?: string[]
  normalized?: number
}

export interface MemoryQueryResponse {
  keyword: string
  match_mode?: string
  count: number
  hits: MemoryQueryHit[]
}

export interface NetworkGraphMeta {
  similarity_threshold?: number
  cross_cluster_threshold?: number
  relation_boost?: number
  include_sleep_relations?: boolean
  use_embedding_layout?: boolean
  max_neighbors_per_node?: number
  embedded_node_count?: number
  edge_counts?: Record<string, number>
}

export interface NetworkGraphResponse {
  nodes: NetworkNode[]
  edges: NetworkEdge[]
  layout?: Record<string, { x: number; y: number }>
  meta?: NetworkGraphMeta
}

export interface ConfigSummary {
  llm?: {
    model?: string
    base_url?: string
    api_key?: string
    configured?: boolean
  }
  embedding?: {
    enabled?: boolean
    model?: string
    base_url?: string
    api_key?: string
    provider_hint?: string
    setup_hint?: string
  }
  session_mode_map?: Record<string, string>
}

export interface SessionState {
  tick?: number
  mode?: string
  enabled?: boolean
}

export interface SystemStatus {
  version?: string
  buckets?: {
    permanent?: number
    dynamic?: number
    archive?: number
    feel?: number
    total?: number
    total_size_kb?: number
  }
  decay_mode?: string
  embedding_enabled?: boolean
  buckets_dir?: string
  lab_store?: boolean
  using_env_password?: boolean
  subjective_time?: SessionState
  config_summary?: ConfigSummary
}

export interface HostVaultInfo {
  value: string
  source?: string
  env_file?: string
  note?: string
}

export interface DemoStatus {
  present: boolean
  /** False when demo_mode / EMBER_DEMO gate is off */
  enabled?: boolean
  seeded_at?: string
  bucket_count?: number
  pending_count?: number
  chain_id?: string
  group_id?: string
}

export interface DemoSeedResult {
  status: string
  message?: string
  bucket_count?: number
  pending_count?: number
  embeddings_written?: number
  seeded_at?: string
}

export interface DemoClearResult {
  status: string
  message?: string
  deleted_buckets?: number
}

export interface LabStatus {
  lab_store: boolean
  buckets_dir: string
  marker?: boolean
  card_count?: number
  chain_count?: number
  bucket_md_count?: number
}

export interface LabWipeResult {
  status: string
  buckets_dir?: string
  deleted_files?: number
  deleted_dirs?: number
}

export interface PendingIngestItem {
  id: string
  name: string
  content_preview: string
  source: string
  domain: string[]
  created?: string
}

export interface ChatSettings {
  show_thinking: boolean
  /** @deprecated Prefer max_output_tokens; kept for older conversations */
  depth: 'fast' | 'standard' | 'deep'
  /** Max assistant output tokens for this conversation */
  max_output_tokens: number
  /** Per-conversation auto memory surfacing; falls back to global when unset */
  auto_surface: boolean
}

export const CHAT_MAX_OUTPUT_TOKENS_MIN = 0
export const CHAT_MAX_OUTPUT_TOKENS_MAX = 32768
/** 0 = unlimited (backend omits max_tokens) */
export const CHAT_MAX_OUTPUT_TOKENS_DEFAULT = 0

export function resolveMaxOutputTokens(settings?: Partial<ChatSettings> | null): number {
  const raw = settings?.max_output_tokens
  if (typeof raw === 'number' && Number.isFinite(raw)) {
    return Math.max(
      CHAT_MAX_OUTPUT_TOKENS_MIN,
      Math.min(CHAT_MAX_OUTPUT_TOKENS_MAX, Math.round(raw)),
    )
  }
  // 未显式设置 max_output_tokens 时一律不限制（depth 仅控制温度/思考，不再封顶输出 token）
  return CHAT_MAX_OUTPUT_TOKENS_DEFAULT
}

export interface ConversationSummary {
  id: string
  title: string
  created_at?: string
  updated_at?: string
  preview?: string
  message_count?: number
  seeded_card_count?: number
  seeded_segment_count?: number
  seed_phase_active?: boolean
  memory_group_id?: string | null
  memory_group_label?: string | null
  mode?: 'chat' | 'project'
  project_id?: string
}

export interface ChatAttachment {
  id: string
  filename?: string
  mime_type?: string
  size?: number
  url?: string
}

export interface ChatToolAction {
  name: string
  result: string
  status?: 'running' | 'done'
}

/** Chronological thinking / tool steps before the final answer. */
export type ChatTracePart =
  | { type: 'thinking'; content: string }
  | { type: 'tool'; name: string; result?: string; status?: 'running' | 'done' }

export interface ChatTurnTiming {
  memory_ms?: number
  tools_ms?: number
  llm_first_token_ms?: number
  llm_ms?: number
  live_ms?: number
  persist_ms?: number
  total_ms?: number
  prompt_tokens?: number
  completion_tokens?: number
  total_tokens?: number
  context_tokens?: number
  context_limit?: number
}

export interface SurfacedTimelineNode {
  bucket_id: string
  chain_id?: string
  node_index?: number
  name?: string
  topic_ref?: string | null
  topic_name?: string | null
  preview?: string
}

export interface MemoryRef {
  id: string
  name: string
  about?: string
  ref?: string | null
  preview?: string
  anchor_node?: number
  surface_mode?: string
  node_range?: string
  node_count?: number
  timeline_nodes?: SurfacedTimelineNode[]
}

export interface ChatMessage {
  id: string
  role: 'user' | 'assistant' | 'system'
  content: string
  thinking?: string
  /** Ordered thinking/tool steps; when present, render instead of dumping tools at the bottom. */
  trace?: ChatTracePart[]
  memory_refs?: MemoryRef[]
  tool_actions?: ChatToolAction[]
  attachments?: ChatAttachment[]
  created_at?: string
  conflict_hint?: boolean
  conflicts?: ConflictReportEntry[]
  timing?: ChatTurnTiming
}

export interface ConversationDetail {
  id: string
  title: string
  created_at?: string
  updated_at?: string
  messages: ChatMessage[]
  settings?: Partial<ChatSettings>
  seeded_card_ids?: string[]
  seeded_segment_groups?: string[]
  seed_injected_index?: number
  memory_scope?: { group_ids?: string[] }
  memory_group_ids?: string[]
  mode?: 'chat' | 'project'
  project_id?: string
}

export interface ProjectSummary {
  id: string
  name: string
  root?: string
  created_at?: string
  updated_at?: string
}

export interface VersionLogEntry {
  ts?: string
  created_at?: string
  op?: string
  path?: string
  project_id?: string
  snapshot?: string | null
  pre_snapshot?: string | null
  file_created_at?: string | null
  file_modified_at?: string | null
  summary?: string
  bytes?: number
}

export interface StyleCalibrationSample {
  user?: string
  probe?: string
  reference?: string
  reference_excerpt?: string
  trial?: string
  objective?: number
}

export interface PersonaSamplePreview {
  mode?: 'dialogue' | 'corpus'
  dialect?: 'bracket' | 'colon' | null
  speakers?: Array<{ name: string; turns: number; chars: number }>
  rounds_estimate?: number
  segments_estimate?: number
  round_count?: number
  segment_count?: number
  corpus_chars?: number
  corpus_sufficient?: boolean
  warnings?: string[]
}

export interface PersonaBlocks {
  identity?: string
  voice?: string
  rhythm?: string
  surface?: string
  catchphrase?: string[]
}

export interface PersonaCatchphraseModule {
  trigger?: string
  response_pattern?: string
}

export interface PersonaModules {
  core?: string
  voice?: string
  posture?: string
  boundary?: string
  surface?: string
  catchphrase?: Array<string | PersonaCatchphraseModule>
}

export interface CalibrationDiagnostic {
  scores?: Record<string, number>
  surface_obj?: number
  weak_modules?: string[]
  suggestions?: Record<string, string>
}

export interface StyleCalibrationCandidate {
  label?: string
  anchor_preview?: string
  score?: number
  dimensions?: Record<string, number>
}

export interface CalibrationHistoryEntry {
  ts?: string
  score?: number
  dimensions?: Record<string, number>
  tone_anchor?: string
  sample_mode?: string
  sample_hash?: string
  strategy?: string
}

export interface StyleCalibration {
  score?: number
  dimensions?: Record<string, number>
  rounds_used?: number
  holdout_size?: number
  samples?: StyleCalibrationSample[]
  calibrated_at?: string
  status?: 'pending_confirm' | 'applied' | 'rejected' | string
  pending_tone_anchor?: string
  pending_blocks?: PersonaBlocks
  pending_modules?: PersonaModules
  pending_constraints?: Record<string, unknown>
  pending_traits?: Record<string, string | string[]>
  block_suggestions?: Record<string, string>
  module_suggestions?: Record<string, string>
  weak_modules?: string[]
  surface_obj?: number
  diagnostic?: CalibrationDiagnostic
  below_min_score?: boolean
  min_score_to_apply?: number
  skipped_holdout?: number
  sample_mode?: 'dialogue' | 'corpus'
  segments_used?: number
  speakers?: Array<{ name: string; turns?: number; chars?: number }>
  exemplars?: string[]
  candidates?: StyleCalibrationCandidate[]
  sample_hash?: string
  strategy?: 'fresh' | 'continue' | string
  converged?: boolean
  convergence_hint?: string
  history?: CalibrationHistoryEntry[]
}

export interface StyleProfile {
  tone_anchor: string
  traits?: Record<string, string | string[]>
  constraints?: Record<string, unknown>
  persona_blocks?: PersonaBlocks
  persona_modules?: PersonaModules
  calibration?: StyleCalibration | null
  exemplars?: string[]
  calibration_history?: CalibrationHistoryEntry[]
  analyzed_at?: string
  sample_size?: number
  manual?: boolean
}

export type PersonaAnchorSource = 'default' | 'group' | 'calibration'

export interface PersonaAnchorInfo {
  anchor: string
  source: PersonaAnchorSource
  group_id?: string | null
  constraints?: Record<string, unknown> | null
  constraints_text?: string
  adopted_at?: string | null
  calibration_score?: number | null
}

export interface PersonaInjectionDebug extends PersonaAnchorInfo {
  injected?: boolean
  injection_kind?: string
  wrap?: string
  injection_position?: string
  gap_turns?: number
  injection_text?: string
}

export interface MemoryGroupSummary {
  id: string
  label: string
  source_kind?: string
  source_ref?: string
  chain_count?: number
  turn_count?: number
  card_count?: number
  preview?: string
  memory_count?: number
  created?: string
  updated?: string
  style_profile?: StyleProfile | null
  immutable?: boolean
  collection?: string
}

/** Shared bucket for in-app chat without explicit import binding. */
export const DEFAULT_LIVE_GROUP_ID = 'mg_reverie_live'

export interface MemoryVaultTurn {
  index: number
  role: string
  content: string
}

export interface MemoryVaultCard {
  id: string
  title: string
  chain_title?: string
  summary?: string
  category?: string
  topic_labels?: string[]
  timeline_order?: number | null
  node_start?: number | null
  node_end?: number | null
  chain_id?: string
  /** 0–1 importance */
  importance?: number
  score?: number | null
  source_at?: string | null
  created?: string | null
  updated?: string | null
}

export interface MemoryVaultChain {
  id: string
  chain_id: string
  title: string
  updated?: string
  slice_status?: string
  slice_error?: string
  storage_mode?: string
  turn_count?: number
  memory_count?: number
  context_tail?: {
    turns?: MemoryVaultTurn[]
    preview?: string
    text?: string
  }
  cards?: MemoryVaultCard[]
}

export interface MemoryGroupVault {
  group: MemoryGroupSummary
  chains: MemoryVaultChain[]
}

export interface MemoryGroupContinuation {
  group_id: string
  chains: Array<{
    id: string
    title?: string
    turns: MemoryVaultTurn[]
  }>
}

export interface MemoryChainSummary {
  id: string
  chain_id: string
  title: string
  summary?: string
  preview?: string
  turn_count?: number
  source?: string
  memory_group_id?: string | null
  memory_group?: MemoryGroupSummary | null
  storage_mode?: string
  slice_status?: string
  slice_error?: string
  keep_recent_turns?: number
  context_tail_from_node?: number
  card_count?: number
  updated?: string
}

export interface MemorySegmentCardSummary {
  id: string
  title?: string
  category?: string
}

export interface MemorySegmentSummary {
  id: string
  segment_group: string
  title: string
  summary?: string
  card_count?: number
  segment_total?: number
  chain_id?: string
  memory_group_id?: string | null
  timeline_order?: number | null
  topic_labels?: string[]
  card_titles?: string[]
  cards?: MemorySegmentCardSummary[]
}

export interface BatchImportConversationItem {
  index: number
  title: string
  status: 'ok' | 'error' | 'skipped'
  error?: string
  reason?: string
  group_id?: string
}

export interface BatchImportConversationsResult {
  total?: number
  ok?: number
  failed?: number
  skipped?: number
  items?: BatchImportConversationItem[]
}

export interface BatchImportResult {
  conversations?: BatchImportConversationsResult
  context_card?: { status: string; card_id?: string; error?: string }
}

export interface ImportConversationPayload {
  text: string
  title?: string
  memory_group_label?: string
  memory_group_id?: string
  source_ref?: string
  apply_slice?: boolean
  collection?: string
  /** Single day when export has no timestamps (#27) */
  conversation_date?: string
  /** Approximate span when export has no timestamps (#27) */
  date_range?: { start?: string; end?: string }
}

export interface SliceBackfillResult {
  queued: number
  chain_ids: string[]
}

export interface ImportConversationResult {
  chain_id: string
  memory_group_id: string
  memory_group?: MemoryGroupSummary
  style_profile?: StyleProfile | null
  title?: string
  turn_count?: number
  storage_mode?: string
  slice_status?: string
  card_count?: number
  saved_card_ids?: string[]
  needs_slice?: boolean
  slice_skipped?: boolean
  slice_error?: string
  message?: string
}

export interface MemoryCardSummary {
  id: string
  title: string
  summary?: string
  category?: string
  timeline_order?: number | null
  topic_labels?: string[]
  /** 0–1 importance */
  importance?: number
  score?: number | null
  source_at?: string | null
  created?: string | null
  updated?: string | null
}

export interface MemoryCardBeat {
  node_index?: number
  note?: string
}

export interface MemoryCardDetail extends MemoryCardSummary {
  excerpt?: string
  chain_id?: string
  node_start?: number
  node_end?: number
  beats?: MemoryCardBeat[]
  prev_card_id?: string | null
  next_card_id?: string | null
  segment_group?: string
  segment_index?: number
  segment_total?: number
}

/** 种子批次尚未播完时为 true（此阶段不应出现浮现 popup） */
export function isSeedPhaseActive(
  conv: Pick<
    ConversationDetail,
    'seeded_card_ids' | 'seeded_segment_groups' | 'seed_injected_index'
  > | null | undefined,
): boolean {
  const segments = conv?.seeded_segment_groups
  if (segments?.length) {
    return (conv!.seed_injected_index ?? 0) < segments.length
  }
  const ids = conv?.seeded_card_ids
  if (!ids?.length) return false
  return (conv!.seed_injected_index ?? 0) < ids.length
}

export type ChatTokenUsage = {
  prompt_tokens?: number
  completion_tokens?: number
  total_tokens?: number
}

export type ChatStreamEvent = {
  type: 'token' | 'reasoning' | 'memory' | 'persona' | 'tool' | 'conflict' | 'done' | 'error' | 'warn' | 'status' | 'context' | 'tool_markup_confirm'
  message?: string
  content?: string
  items?: MemoryRef[]
  injection?: PersonaInjectionDebug
  conflicts?: ConflictReportEntry[]
  name?: string
  result?: string
  status?: 'running' | 'done'
  phase?: string
  message_id?: string
  thinking?: string | null
  tool_actions?: ChatToolAction[]
  trace?: ChatTracePart[]
  error?: string
  model?: string
  usage?: ChatTokenUsage | null
  timing?: ChatTurnTiming
  used?: number
  limit?: number
  pct?: number
  context?: { used: number; limit: number; pct?: number }
  confirm_id?: string
  tools?: Array<{ name?: string; arguments?: Record<string, unknown>; summary?: string }>
  body_text?: string
  leftover?: string
  tool_markup_confirm_id?: string | null
}

export interface BreathHit {
  id: string
  name?: string
  title?: string
  content_preview?: string
  summary?: string
  timestamp?: string
  chain_id?: string | null
  node_index?: number | null
  type?: string
  valence?: number
  arousal?: number
  last_active?: string
  retrieval_score?: number
  score?: number
  normalized?: number
  match_mode?: string
  source?: string
  // Reverie v2: Spreading Activation
  spreading_activation?: number
  activation_hops?: number
  activation_source?: string[]
  is_seed?: boolean
}
