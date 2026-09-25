import { useState, useMemo, useEffect } from 'react'
import type { MemoryListItem } from '../lib/api'
import { MemoryVaultPage } from './MemoryVaultPage'
import { MemoryCard, MemoryCardSkeleton } from './MemoryCard'
import { formatDate } from '../lib/memoryUi'
import { useT } from '../contexts/LanguageContext'

type MemoryFilter = 'all' | 'pinned' | string
const CATEGORY_FILTER_VISIBLE = 5

export function MemoriesPage({
  memories,
  loading,
  onSelect,
  forceTab,
  hideTabs = false,
  embedded = false,
}: {
  memories: MemoryListItem[]
  loading: boolean
  onSelect: (item: Partial<MemoryListItem> & { id: string }) => void
  forceTab?: 'vault' | 'legacy'
  hideTabs?: boolean
  embedded?: boolean
}) {
  const { t } = useT()
  const [tab, setTab] = useState<'vault' | 'legacy'>(forceTab ?? 'vault')
  const [filter, setFilter] = useState<MemoryFilter>('all')
  const [categoriesExpanded, setCategoriesExpanded] = useState(false)

  useEffect(() => {
    if (forceTab) setTab(forceTab)
  }, [forceTab])

  const categories = useMemo(() => {
    const set = new Set<string>()
    memories.forEach(m => {
      if (m.category) set.add(m.category)
    })
    return Array.from(set).sort()
  }, [memories])

  const filtered = useMemo(() => {
    if (filter === 'all') return memories
    if (filter === 'pinned') return memories.filter(m => m.pinned)
    return memories.filter(m => m.category === filter)
  }, [memories, filter])

  const pinned = useMemo(() => memories.filter(m => m.pinned).length, [memories])
  const latest = useMemo(() => memories[0]?.created_at ?? null, [memories])

  const visibleCategories = useMemo(() => {
    const base = categoriesExpanded ? categories : categories.slice(0, CATEGORY_FILTER_VISIBLE)
    if (
      filter !== 'all' && filter !== 'pinned'
      && categories.includes(filter) && !base.includes(filter)
    ) {
      return [...base, filter]
    }
    return base
  }, [categories, categoriesExpanded, filter])
  const hiddenCategoryCount = Math.max(0, categories.length - CATEGORY_FILTER_VISIBLE)

  const baseFilters = [
    ['all', t('common.all')] as const,
    ['pinned', t('common.pinned')] as const,
  ]

  const statsRow = (
    <div className="stats-row">
      <div className="stat-block">
        <div className="stat-label">{t('memories.totalCount')}</div>
        <div className="stat-num">{loading ? '…' : memories.length}</div>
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
        {visibleCategories.map(cat => (
          <button
            key={cat}
            className={`filter-btn filter-btn-domain${filter === cat ? ' active' : ''}`}
            onClick={() => setFilter(cat)}
          >
            {cat}
          </button>
        ))}
        {hiddenCategoryCount > 0 && !categoriesExpanded && (
          <button
            type="button"
            className="filter-btn filter-btn-more"
            onClick={() => setCategoriesExpanded(true)}
          >
            {t('common.moreDomains', { n: hiddenCategoryCount })}
          </button>
        )}
        {categoriesExpanded && categories.length > CATEGORY_FILTER_VISIBLE && (
          <button
            type="button"
            className="filter-btn filter-btn-more"
            onClick={() => setCategoriesExpanded(false)}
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
        <div className="loading-text">{memories.length === 0 ? t('memories.empty') : t('memories.noMatch')}</div>
      ) : (
        <div className="memory-grid">
          {filtered.map(m => (
            <MemoryCard key={m.id} memory={m} onSelect={onSelect} />
          ))}
        </div>
      )}
        </>
      )}
    </div>
  )
}
