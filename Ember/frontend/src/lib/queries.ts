import { useQuery } from '@tanstack/react-query'
import {
  api,
  type MemoryDetailResponse,
  type RawMemoryItem,
} from './api'

export type MascotState = 'idle' | 'sleeping' | 'wandering'

export function modeToMascotState(mode?: string): MascotState {
  const m = (mode || 'companion').toLowerCase()
  if (m === 'sleep' || m === 'transient') return 'sleeping'
  if (m === 'wander' || m === 'playful') return 'wandering'
  return 'idle'
}

export const queryKeys = {
  memories: ['memories'] as const,
  memory: (id: string) => ['memory', id] as const,
  conversations: (q?: string) =>
    q?.trim() ? (['conversations', q.trim()] as const) : (['conversations'] as const),
  conversation: (id: string) => ['conversation', id] as const,
  memoryGroups: ['memory-groups'] as const,
  projects: ['projects'] as const,
  defaultLiveGroup: ['memory-groups', 'default-live'] as const,
  surfacingSettings: ['surfacing-settings'] as const,
  status: ['status'] as const,
  config: ['config'] as const,
  chainsSettings: ['chains-settings'] as const,
  session: ['session'] as const,
  memoryGroupVault: (groupId: string) => ['memory-group-vault', groupId] as const,
  memoryChains: (groupId: string) => ['memory-chains', groupId] as const,
  memoryGroupContinuation: (groupId: string) =>
    ['memory-group-continuation', groupId] as const,
}

export function chainsHavePendingSlice(
  chains: Array<{ slice_status?: string }> | undefined,
): boolean {
  return (chains || []).some(
    ch => ch.slice_status === 'pending' || ch.slice_status === 'running',
  )
}

export function useMemoriesQuery(enabled = true) {
  return useQuery({
    queryKey: queryKeys.memories,
    queryFn: () => api.memories(),
    enabled,
  })
}

export function useMemoryQuery(id: string | null | undefined) {
  return useQuery({
    queryKey: queryKeys.memory(id ?? ''),
    queryFn: () => api.getMemory(id!),
    enabled: !!id,
  })
}

export function useConversationsQuery(search?: string, enabled = true) {
  const q = search?.trim()
  return useQuery({
    queryKey: queryKeys.conversations(q),
    queryFn: () =>
      q ? api.searchConversations(q) : api.listConversations(),
    enabled,
    select: data => data.conversations || [],
  })
}

export function useConversationQuery(id: string | null | undefined) {
  return useQuery({
    queryKey: queryKeys.conversation(id ?? ''),
    queryFn: () => api.getConversation(id!),
    enabled: !!id,
  })
}

export function useMemoryGroupsQuery(enabled = true) {
  return useQuery({
    queryKey: queryKeys.memoryGroups,
    queryFn: () => api.listMemoryGroups(),
    enabled,
    select: data => data.groups || [],
  })
}

export function useProjectsQuery(enabled = true) {
  return useQuery({
    queryKey: queryKeys.projects,
    queryFn: () => api.listProjects(),
    enabled,
    select: data => data.projects || [],
  })
}

export function useDefaultLiveGroupQuery(enabled = true) {
  return useQuery({
    queryKey: queryKeys.defaultLiveGroup,
    queryFn: () => api.getDefaultLiveGroup(),
    enabled,
  })
}

export function useSurfacingSettingsQuery(enabled = true) {
  return useQuery({
    queryKey: queryKeys.surfacingSettings,
    queryFn: () => api.surfacingSettings(),
    enabled,
  })
}

export function useStatusQuery(enabled = true) {
  return useQuery({
    queryKey: queryKeys.status,
    queryFn: () => api.status(),
    enabled,
  })
}

export function useConfigQuery(enabled = true) {
  return useQuery({
    queryKey: queryKeys.config,
    queryFn: () => api.getConfig(),
    enabled,
  })
}

export function useChainsSettingsQuery(enabled = true) {
  return useQuery({
    queryKey: queryKeys.chainsSettings,
    queryFn: () => api.chainsSettings(),
    enabled,
  })
}

export function useSessionQuery(enabled = true) {
  return useQuery({
    queryKey: queryKeys.session,
    queryFn: () => api.getSession(),
    enabled,
    refetchInterval: 30_000,
  })
}

export function useMemoryGroupVaultQuery(groupId: string | null | undefined) {
  return useQuery({
    queryKey: queryKeys.memoryGroupVault(groupId ?? ''),
    queryFn: () => api.getMemoryGroupVault(groupId!),
    enabled: !!groupId,
    refetchInterval: query =>
      chainsHavePendingSlice(query.state.data?.chains) ? 4_000 : false,
  })
}

export function useMemoryChainsQuery(
  groupId: string | null | undefined,
  chainId: string | null | undefined,
  enabled = false,
) {
  return useQuery({
    queryKey: queryKeys.memoryChains(groupId ?? ''),
    queryFn: () => api.listMemoryChains(groupId!),
    enabled: enabled && !!groupId && !!chainId,
    refetchInterval: query => {
      if (!chainId) return false
      const chain = (query.state.data?.chains || []).find(c => c.id === chainId)
      const status = chain?.slice_status
      if (!status || status === 'done' || status === 'failed' || status === 'skipped') {
        return false
      }
      return 3_000
    },
  })
}

/** Map full memory detail into RawMemoryItem for list/detail UI. */
export function memoryDetailToListRaw(d: MemoryDetailResponse): RawMemoryItem {
  const category =
    d.category ||
    (Array.isArray(d.domain) && d.domain[0] ? String(d.domain[0]) : undefined)
  return {
    id: d.id,
    name: d.name,
    title: d.title || d.name,
    type: d.type,
    category,
    domain: d.domain,
    chain_id: d.chain_id,
    last_active: d.last_active,
    importance: d.importance,
    topic_labels: d.topic_labels ?? d.tags,
    tags: d.tags,
    ref: d.ref,
    pinned: d.pinned,
    chunk_count: d.chunk_count,
    content_preview: d.content_preview,
    content: d.content,
    custom_scores: d.custom_scores,
    parent_id: d.parent_id,
    chunk_index: d.chunk_index,
  }
}
