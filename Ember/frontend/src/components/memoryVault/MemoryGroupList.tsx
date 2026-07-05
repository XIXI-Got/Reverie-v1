import type { MemoryGroupContinuation, MemoryGroupSummary, MemoryVaultTurn } from '../../lib/api'
import { useT } from '../../contexts/LanguageContext'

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

export function MemoryGroupList({
  groups,
  loading,
  expandedGroupId,
  expandLoading,
  continuationCache,
  onToggleExpand,
  onOpenGroup,
  onImportClick,
  onBackfillClick,
  backfillLoading,
  backfillPolling,
}: {
  groups: MemoryGroupSummary[]
  loading: boolean
  expandedGroupId: string | null
  expandLoading: boolean
  continuationCache: Record<string, MemoryGroupContinuation>
  onToggleExpand: (group: MemoryGroupSummary, e: React.MouseEvent) => void
  onOpenGroup: (group: MemoryGroupSummary) => void
  onImportClick: () => void
  onBackfillClick: () => void
  backfillLoading?: boolean
  backfillPolling?: boolean
}) {
  const { t } = useT()
  const backfillBusy = backfillLoading || backfillPolling

  return (
    <>
      <div className="filter-bar">
        <button type="button" className="filter-btn active">{t('common.all')}</button>
        <button type="button" className="filter-btn filter-btn-seed" onClick={onImportClick}>
          {t('memories.importMemory')}
        </button>
        <button
          type="button"
          className="filter-btn"
          disabled={backfillBusy}
          onClick={onBackfillClick}
        >
          {backfillPolling ? t('memories.backfillInProgress') : t('memories.backfillSlice')}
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
        </div>
      )}
    </>
  )
}
