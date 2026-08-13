import { useEffect, useMemo, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { api, type MemoryGroupContinuation, type MemoryGroupSummary } from '../lib/api'
import { queryKeys, useMemoryGroupVaultQuery, useMemoryGroupsQuery } from '../lib/queries'
import { MemoryCardDetail } from './MemoryCardDetail'
import { setLastMemoryGroupId } from '../lib/memoryGroupPrefs'
import { useT } from '../contexts/LanguageContext'
import { GroupVaultView, type VaultFilter } from './memoryVault/GroupVaultView'
import { MemoryGroupList } from './memoryVault/MemoryGroupList'
import { VaultImportFlow } from './memoryVault/VaultImportFlow'

type View =
  | { kind: 'list' }
  | { kind: 'group'; groupId: string; label: string }

type Props = {
  initialGroupId?: string | null
  onSelectCard?: (cardId: string) => void
}

export function MemoryVaultPage({ initialGroupId, onSelectCard }: Props) {
  const { t } = useT()
  const queryClient = useQueryClient()
  const [view, setView] = useState<View>({ kind: 'list' })
  const [error, setError] = useState('')
  const [importOpen, setImportOpen] = useState(false)
  const [batchGroupId, setBatchGroupId] = useState<string | null>(null)
  const [cardDetailId, setCardDetailId] = useState<string | null>(null)
  const [expandedGroupId, setExpandedGroupId] = useState<string | null>(null)
  const [expandLoading, setExpandLoading] = useState(false)
  const [continuationCache, setContinuationCache] = useState<Record<string, MemoryGroupContinuation>>({})
  const [filter, setFilter] = useState<VaultFilter>('all')
  const [slicing, setSlicing] = useState<string | null>(null)
  const {
    data: groups = [],
    isLoading: loading,
    isError: groupsError,
    error: groupsQueryError,
    refetch: refetchGroups,
  } = useMemoryGroupsQuery()

  const activeGroupId = view.kind === 'group' ? view.groupId : null
  const {
    data: vault = null,
    isLoading: vaultLoading,
    isError: vaultError,
    error: vaultQueryError,
  } = useMemoryGroupVaultQuery(activeGroupId)

  const collectionSuggestions = useMemo(() => {
    const names = new Set<string>()
    for (const group of groups) {
      const collection = (group.collection || '').trim()
      if (collection) names.add(collection)
    }
    return Array.from(names).sort((a, b) => a.localeCompare(b, undefined, { sensitivity: 'base' }))
  }, [groups])

  async function handleCollectionUpdated() {
    await queryClient.invalidateQueries({ queryKey: queryKeys.memoryGroups })
    if (view.kind === 'group') {
      await queryClient.invalidateQueries({
        queryKey: queryKeys.memoryGroupVault(view.groupId),
      })
    }
  }


  useEffect(() => {
    if (groupsError) {
      setError(groupsQueryError instanceof Error ? groupsQueryError.message : t('common.loadFailed'))
    } else if (vaultError && view.kind === 'group') {
      setError(vaultQueryError instanceof Error ? vaultQueryError.message : t('memories.loadGroupFailed'))
    }
  }, [groupsError, groupsQueryError, vaultError, vaultQueryError, view.kind, t])

  useEffect(() => {
    if (!initialGroupId || !groups.length) return
    const g = groups.find(x => x.id === initialGroupId)
    if (g) openGroup(g)
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialGroupId, groups.length])

  function openGroup(group: MemoryGroupSummary) {
    setLastMemoryGroupId(group.id)
    setFilter('all')
    setExpandedGroupId(null)
    setError('')
    setView({ kind: 'group', groupId: group.id, label: group.label })
  }

  async function toggleExpand(group: MemoryGroupSummary, e: React.MouseEvent) {
    e.stopPropagation()
    if (expandedGroupId === group.id) {
      setExpandedGroupId(null)
      return
    }
    setExpandedGroupId(group.id)
    if (continuationCache[group.id]) return
    setExpandLoading(true)
    try {
      const data = await api.getMemoryGroupContinuation(group.id)
      setContinuationCache(prev => ({ ...prev, [group.id]: data }))
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : t('memories.loadChainFailed'))
    } finally {
      setExpandLoading(false)
    }
  }

  async function handleImported(groupId: string) {
    setBatchGroupId(groupId)
    await queryClient.invalidateQueries({ queryKey: queryKeys.memoryGroups })
    setContinuationCache(prev => {
      const next = { ...prev }
      delete next[groupId]
      return next
    })
    const data = await queryClient.fetchQuery({
      queryKey: queryKeys.memoryGroups,
      queryFn: () => api.listMemoryGroups(),
    })
    const found = (data.groups || []).find(x => x.id === groupId)
    if (found) openGroup(found)
  }

  async function retrySlice(chainId: string) {
    if (!vault || slicing) return
    setSlicing(chainId)
    setError('')
    try {
      await api.sliceChain(chainId, true)
      setContinuationCache(prev => {
        const next = { ...prev }
        delete next[vault.group.id]
        return next
      })
      await queryClient.invalidateQueries({
        queryKey: queryKeys.memoryGroupVault(vault.group.id),
      })
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : t('memories.sliceFailed'))
    } finally {
      setSlicing(null)
    }
  }


  return (
    <div className="memory-vault-page">
      {error && <div className="chat-error memory-vault-error">{error}</div>}

      {view.kind === 'list' && (
        <MemoryGroupList
          groups={groups}
          loading={loading}
          expandedGroupId={expandedGroupId}
          expandLoading={expandLoading}
          continuationCache={continuationCache}
          onToggleExpand={toggleExpand}
          onOpenGroup={openGroup}
          onImportClick={() => setImportOpen(true)}
        />
      )}

      {view.kind === 'group' && (
        <GroupVaultView
          vault={vault}
          loading={vaultLoading}
          groupLabel={view.label}
          filter={filter}
          collectionSuggestions={collectionSuggestions}
          onFilterChange={setFilter}
          onBack={() => {
            setView({ kind: 'list' })
            setFilter('all')
          }}
          onSelectCard={onSelectCard ?? setCardDetailId}
          onRetrySlice={retrySlice}
          onCollectionUpdated={handleCollectionUpdated}
          slicing={slicing}
        />
      )}

      <VaultImportFlow
        open={importOpen}
        batchGroupId={batchGroupId}
        groups={groups}
        onClose={() => setImportOpen(false)}
        onImported={handleImported}
        onViewGroup={gid => {
          const g = groups.find(x => x.id === gid)
          if (g) openGroup(g)
          else refetchGroups()
        }}
      />

      {cardDetailId && !onSelectCard && (
        <MemoryCardDetail
          cardId={cardDetailId}
          onClose={() => setCardDetailId(null)}
        />
      )}
    </div>
  )
}
