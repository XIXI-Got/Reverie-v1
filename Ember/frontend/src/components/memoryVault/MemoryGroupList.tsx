import { useCallback, useMemo, useState } from 'react'
import type { MemoryGroupContinuation, MemoryGroupSummary, MemoryVaultTurn } from '../../lib/api'
import { useT } from '../../contexts/LanguageContext'

const COLLECTION_EXPANDED_KEY = 'ember.vault.collectionExpanded'

function loadCollectionExpanded(): Record<string, boolean> {
  try {
    const raw = localStorage.getItem(COLLECTION_EXPANDED_KEY)
    return raw ? JSON.parse(raw) as Record<string, boolean> : {}
  } catch {
    return {}
  }
}

function saveCollectionExpanded(state: Record<string, boolean>) {
  try {
    localStorage.setItem(COLLECTION_EXPANDED_KEY, JSON.stringify(state))
  } catch {
    /* ignore quota errors */
  }
}

function normalizeCollection(value: string | undefined): string {
  return (value || '').trim()
}

function partitionGroups(groups: MemoryGroupSummary[]) {
  const uncategorized: MemoryGroupSummary[] = []
  const byCollection = new Map<string, MemoryGroupSummary[]>()

  for (const group of groups) {
    const collection = normalizeCollection(group.collection)
    if (!collection) {
      uncategorized.push(group)
    } else {
      const list = byCollection.get(collection) || []
      list.push(group)
      byCollection.set(collection, list)
    }
  }

  const collections = Array.from(byCollection.entries()).sort(([a], [b]) =>
    a.localeCompare(b, undefined, { sensitivity: 'base' }),
  )
  return { uncategorized, collections }
}

function timeAgo(iso: string | null | undefined, justNowLabel: string): string {
  if (!iso) return '—'
  const h = Math.floor((Date.now() - new Date(iso).getTime()) / 3_600_000)
  if (h < 1) return justNowLabel
  if (h < 24) return `${h}h ago`
  const d = Math.floor(h / 24)
  if (d < 30) return `${d}d ago`
  if (d < 365) return `${Math.floor(d / 30)}mo ago`
  return `${Math.floor(d / 365)}y ago`
}

function groupPreview(group: MemoryGroupSummary): string {
  const raw = (group.preview || '').trim()
  if (!raw) return ''
  return raw.length > 120 ? `${raw.slice(0, 119)}…` : raw
}

function groupStatsLine(
  group: MemoryGroupSummary,
  t: (key: string, vars?: Record<string, string | number>) => string,
): string {
  return t('memories.groupStats', {
    chains: group.chain_count ?? 0,
    turns: group.turn_count ?? 0,
    cards: group.card_count ?? 0,
    memories: group.memory_count ?? 0,
  })
}

function MemoryGroupBar({
  group,
  expanded,
  expanding,
  continuation,
  onToggleExpand,
  onOpen,
}: {
  group: MemoryGroupSummary
  expanded: boolean
  expanding: boolean
  continuation: MemoryGroupContinuation | null
  onToggleExpand: (e: React.MouseEvent) => void
  onOpen: () => void
}) {
  const { t } = useT()
  const hasContinuation = (group.chain_count ?? 0) > 0

  return (
    <div className={`memory-group-bar${expanded ? ' expanded' : ''}`}>
      <div
        className="memory-group-bar-main"
        role="button"
        tabIndex={0}
        onClick={onOpen}
        onKeyDown={e => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault()
            onOpen()
          }
        }}
      >
        <div className="memory-group-bar-text">
          <span className="memory-group-bar-title">
            {group.immutable && (
              <span className="memory-group-lock-icon" title={t('memories.groupLocked')} aria-hidden>
                🔒
              </span>
            )}
            {group.label}
          </span>
          <span className="memory-group-bar-stats">{groupStatsLine(group, t)}</span>
          {groupPreview(group) && (
            <span className="memory-group-bar-preview">{groupPreview(group)}</span>
          )}
        </div>
        <div className="memory-group-bar-meta">
          <span className="memory-group-bar-time">{timeAgo(group.updated, t('memories.justNow'))}</span>
        </div>
      </div>
      {hasContinuation && (
        <button
          type="button"
          className={`memory-group-bar-chevron${expanded ? ' open' : ''}`}
          aria-expanded={expanded}
          aria-label={expanded ? t('memories.collapseChain') : t('memories.expandChain')}
          onClick={onToggleExpand}
        >
          <span className="memory-group-bar-chevron-icon" aria-hidden>
            {expanding ? '…' : '▶'}
          </span>
        </button>
      )}
      {expanded && (
        <div
          className="memory-group-bar-expand"
          onClick={e => e.stopPropagation()}
        >
          {expanding && <div className="loading-text">{t('memories.loadingChain')}</div>}
          {!expanding && continuation && continuation.chains.length === 0 && (
            <div className="loading-text">{t('memories.noChain')}</div>
          )}
          {!expanding && continuation?.chains.map(chain => (
            <ContinuationBlock key={chain.id} title={chain.title} turns={chain.turns} />
          ))}
        </div>
      )}
    </div>
  )
}

function ContinuationBlock({ title, turns }: { title?: string; turns: MemoryVaultTurn[] }) {
  if (!turns.length) return null
  return (
    <div className="memory-continuation-block">
      {title && <div className="memory-continuation-chain-title">{title}</div>}
      <div className="memory-continuation-turns">
        {turns.map(turn => (
          <div key={turn.index} className="memory-continuation-turn">
            <span className="memory-continuation-role">{turn.role}</span>
            <span className="memory-continuation-content">{turn.content}</span>
          </div>
        ))}
      </div>
    </div>
  )
}

function GroupBarList({
  groups,
  expandedGroupId,
  expandLoading,
  continuationCache,
  onToggleExpand,
  onOpenGroup,
}: {
  groups: MemoryGroupSummary[]
  expandedGroupId: string | null
  expandLoading: boolean
  continuationCache: Record<string, MemoryGroupContinuation>
  onToggleExpand: (group: MemoryGroupSummary, e: React.MouseEvent) => void
  onOpenGroup: (group: MemoryGroupSummary) => void
}) {
  return (
    <>
      {groups.map(g => (
        <MemoryGroupBar
          key={g.id}
          group={g}
          expanded={expandedGroupId === g.id}
          expanding={expandLoading && expandedGroupId === g.id}
          continuation={continuationCache[g.id] ?? null}
          onToggleExpand={e => onToggleExpand(g, e)}
          onOpen={() => onOpenGroup(g)}
        />
      ))}
    </>
  )
}

function CollectionSection({
  name,
  groups,
  expanded,
  onToggleSection,
  expandedGroupId,
  expandLoading,
  continuationCache,
  onToggleExpand,
  onOpenGroup,
}: {
  name: string
  groups: MemoryGroupSummary[]
  expanded: boolean
  onToggleSection: () => void
  expandedGroupId: string | null
  expandLoading: boolean
  continuationCache: Record<string, MemoryGroupContinuation>
  onToggleExpand: (group: MemoryGroupSummary, e: React.MouseEvent) => void
  onOpenGroup: (group: MemoryGroupSummary) => void
}) {
  const { t } = useT()

  return (
    <div className={`memory-collection-section${expanded ? ' open' : ''}`}>
      <button
        type="button"
        className="memory-collection-section-header"
        aria-expanded={expanded}
        onClick={onToggleSection}
      >
        <span className={`memory-collection-section-chevron${expanded ? ' open' : ''}`} aria-hidden>
          ▶
        </span>
        <span className="memory-collection-section-title">{name}</span>
        <span className="memory-collection-section-count">
          {t('memories.collectionGroupCount', { n: groups.length })}
        </span>
      </button>
      {expanded && (
        <div className="memory-collection-section-body">
          <GroupBarList
            groups={groups}
            expandedGroupId={expandedGroupId}
            expandLoading={expandLoading}
            continuationCache={continuationCache}
            onToggleExpand={onToggleExpand}
            onOpenGroup={onOpenGroup}
          />
        </div>
      )}
    </div>
  )
}

export function MemoryGroupList({
  groups,
  loading,
  expandedGroupId,
  expandLoading,
  continuationCache,
  onToggleExpand,
  onOpenGroup,
  onImportClick,
}: {
  groups: MemoryGroupSummary[]
  loading: boolean
  expandedGroupId: string | null
  expandLoading: boolean
  continuationCache: Record<string, MemoryGroupContinuation>
  onToggleExpand: (group: MemoryGroupSummary, e: React.MouseEvent) => void
  onOpenGroup: (group: MemoryGroupSummary) => void
  onImportClick: () => void
}) {
  const { t } = useT()
  const [sectionExpanded, setSectionExpanded] = useState<Record<string, boolean>>(loadCollectionExpanded)

  const { uncategorized, collections } = useMemo(() => partitionGroups(groups), [groups])

  const listStats = useMemo(() => {
    const totalMemories = groups.reduce(
      (sum, g) => sum + (g.memory_count ?? g.card_count ?? 0),
      0,
    )
    let latest: string | null = null
    for (const g of groups) {
      if (!g.updated) continue
      if (!latest || new Date(g.updated).getTime() > new Date(latest).getTime()) {
        latest = g.updated
      }
    }
    return { totalMemories, groupCount: groups.length, latest }
  }, [groups])

  const toggleSection = useCallback((name: string) => {
    setSectionExpanded(prev => {
      const next = { ...prev, [name]: !prev[name] }
      saveCollectionExpanded(next)
      return next
    })
  }, [])

  const isSectionOpen = useCallback(
    (name: string) => sectionExpanded[name] ?? false,
    [sectionExpanded],
  )

  return (
    <>
      <div className="stats-row memory-group-list-stats">
        <div className="stat-block">
          <div className="stat-label">{t('memories.totalCount')}</div>
          <div className="stat-num">{loading ? '…' : listStats.totalMemories}</div>
          <div className="stat-sub">{t('common.memoriesUnit')}</div>
        </div>
        <div className="stat-block">
          <div className="stat-label">{t('memories.groupCountLabel')}</div>
          <div className="stat-num">{loading ? '…' : listStats.groupCount}</div>
          <div className="stat-sub">{t('memories.groupCountUnit')}</div>
        </div>
        {listStats.latest && (
          <div className="stat-block">
            <div className="stat-label">{t('memories.latestUpdate')}</div>
            <div className="stat-num-date">{timeAgo(listStats.latest, t('memories.justNow'))}</div>
          </div>
        )}
      </div>

      <div className="filter-bar">
        <button type="button" className="filter-btn active">{t('common.all')}</button>
        <button type="button" className="filter-btn filter-btn-seed" onClick={onImportClick}>
          {t('memories.importMemory')}
        </button>
      </div>

      {loading ? (
        <div className="memory-group-bar-list">
          {Array.from({ length: 4 }).map((_, i) => (
            <div key={i} className="memory-group-bar skeleton-bar" />
          ))}
        </div>
      ) : groups.length === 0 ? (
        <div className="loading-text">{t('memories.noGroups')}</div>
      ) : (
        <div className="memory-group-bar-list">
          {uncategorized.length > 0 && (
            <div className="memory-collection-uncategorized">
              <div className="memory-collection-section-label">
                {t('memories.uncategorizedSection')}
              </div>
              <GroupBarList
                groups={uncategorized}
                expandedGroupId={expandedGroupId}
                expandLoading={expandLoading}
                continuationCache={continuationCache}
                onToggleExpand={onToggleExpand}
                onOpenGroup={onOpenGroup}
              />
            </div>
          )}
          {collections.map(([name, sectionGroups]) => (
            <CollectionSection
              key={name}
              name={name}
              groups={sectionGroups}
              expanded={isSectionOpen(name)}
              onToggleSection={() => toggleSection(name)}
              expandedGroupId={expandedGroupId}
              expandLoading={expandLoading}
              continuationCache={continuationCache}
              onToggleExpand={onToggleExpand}
              onOpenGroup={onOpenGroup}
            />
          ))}
        </div>
      )}
    </>
  )
}
