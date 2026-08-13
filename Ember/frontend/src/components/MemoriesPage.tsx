import { useState, useMemo, useEffect } from 'react'
import type { BucketMeta } from '../lib/api'
import { MemoryVaultPage } from './MemoryVaultPage'
import { MemoryCard, MemoryCardSkeleton } from './MemoryCard'
import { formatDate } from '../lib/memoryUi'
import { useT } from '../contexts/LanguageContext'

type MemoryFilter = 'all' | 'pinned' | 'feel' | string
const DOMAIN_FILTER_VISIBLE = 5

export function MemoriesPage({
  buckets,
  loading,
  onSelect,
  forceTab,
  hideTabs = false,
  embedded = false,
}: {
  buckets: BucketMeta[]
  loading: boolean
  onSelect: (item: Partial<BucketMeta> & { id: string }) => void
  forceTab?: 'vault' | 'legacy'
  hideTabs?: boolean
  embedded?: boolean
}) {
  const { t } = useT()
  const [tab, setTab] = useState<'vault' | 'legacy'>(forceTab ?? 'vault')
  const [filter, setFilter] = useState<MemoryFilter>('all')
  const [domainsExpanded, setDomainsExpanded] = useState(false)

  useEffect(() => {
    if (forceTab) setTab(forceTab)
  }, [forceTab])

  const domains = useMemo(() => {
    const set = new Set<string>()
    buckets.forEach(b => (b.domain || []).forEach(d => set.add(d)))
    return Array.from(set).sort()
  }, [buckets])

  const filtered = useMemo(() => {
    if (filter === 'all') return buckets
    if (filter === 'pinned') return buckets.filter(b => b.pinned)
    if (filter === 'feel') return buckets.filter(b => (b.type || b.source_type) === 'feel')
    return buckets.filter(b => (b.domain || []).includes(filter))
  }, [buckets, filter])

  const pinned  = useMemo(() => buckets.filter(b => b.pinned).length, [buckets])
  const latest  = useMemo(() => buckets[0]?.created_at ?? null, [buckets])

  const visibleDomains = useMemo(() => {
    const base = domainsExpanded ? domains : domains.slice(0, DOMAIN_FILTER_VISIBLE)
    if (
      filter !== 'all' && filter !== 'pinned' && filter !== 'feel'
      && domains.includes(filter) && !base.includes(filter)
    ) {
      return [...base, filter]
    }
    return base
  }, [domains, domainsExpanded, filter])
  const hiddenDomainCount = Math.max(0, domains.length - DOMAIN_FILTER_VISIBLE)

  const baseFilters = [
    ['all', t('common.all')] as const,
    ['pinned', t('common.pinned')] as const,
    ['feel', t('memories.filterFeel')] as const,
  ]

  const statsRow = (
    <div className="stats-row">
      <div className="stat-block">
        <div className="stat-label">{t('memories.totalCount')}</div>
        <div className="stat-num">{loading ? '…' : buckets.length}</div>
        <div className="stat-sub">{t('common.memoriesUnit')}</div>
      </div>
      <div className="stat-block">
        <div className="stat-label">{t('memories.pinnedCount')}</div>
        <div className="stat-num">{loading ? '…' : pinned}</div>
        <div className="stat-sub">{t('memories.highestWeight')}</div>
      </div>
      {latest && (
        <div className="stat-block">
          <div className="stat-label">{t('memories.latestUpdate')}</div>
          <div className="stat-num-date">{formatDate(latest)}</div>
        </div>
      )}
    </div>
  )

  return (
    <div className={embedded ? 'memories-embedded' : 'page memories-page'}>
      {!hideTabs && (
      <div className="memories-tabs">
        <button
          type="button"
          className={`filter-btn${tab === 'vault' ? ' active' : ''}`}
          onClick={() => setTab('vault')}
        >
          {t('memories.tabVault')}
        </button>
        <button
          type="button"
          className={`filter-btn${tab === 'legacy' ? ' active' : ''}`}
          onClick={() => setTab('legacy')}
        >
          {t('memories.tabLegacy')}
        </button>
      </div>
      )}

      {tab === 'legacy' && statsRow}

      {tab === 'vault' ? (
        <MemoryVaultPage onSelectCard={embedded ? id => onSelect({ id, type: 'card' }) : undefined} />
      ) : (
        <>
      <div className="filter-bar">
        {baseFilters.map(([key, label]) => (
          <button
            key={key}
            className={`filter-btn${filter === key ? ' active' : ''}`}
            onClick={() => setFilter(key)}
          >
            {label}
          </button>
        ))}
        {visibleDomains.map(d => (
          <button
            key={d}
            className={`filter-btn filter-btn-domain${filter === d ? ' active' : ''}`}
            onClick={() => setFilter(d)}
          >
            {d}
          </button>
        ))}
        {hiddenDomainCount > 0 && !domainsExpanded && (
          <button
            type="button"
            className="filter-btn filter-btn-more"
            onClick={() => setDomainsExpanded(true)}
          >
            {t('common.moreDomains', { n: hiddenDomainCount })}
          </button>
        )}
        {domainsExpanded && domains.length > DOMAIN_FILTER_VISIBLE && (
          <button
            type="button"
            className="filter-btn filter-btn-more"
            onClick={() => setDomainsExpanded(false)}
          >
            {t('common.collapse')}
          </button>
        )}
      </div>

      {loading ? (
        <div className="memory-grid">
          {Array.from({ length: 6 }).map((_, i) => (
            <MemoryCardSkeleton key={i} />
          ))}
        </div>
      ) : filtered.length === 0 ? (
        <div className="loading-text">{buckets.length === 0 ? t('memories.empty') : t('memories.noMatch')}</div>
      ) : (
        <div className="memory-grid">
          {filtered.map(b => (
            <MemoryCard key={b.id} bucket={b} onSelect={onSelect} />
          ))}
        </div>
      )}
        </>
      )}
    </div>
  )
}
