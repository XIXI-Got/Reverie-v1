import { Fragment, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import type {
  MemoryGroupVault,
  MemoryVaultCard,
  MemoryVaultChain,
} from '../../lib/api'
import { api } from '../../lib/api'
import { useT } from '../../contexts/LanguageContext'

const CATEGORY_LABEL_KEYS: Record<string, string> = {
  '个人记忆': 'memories.categoryPersonal',
  '技术知识': 'memories.categoryTech',
  '观点讨论': 'memories.categoryOpinion',
  '未分类': 'memories.uncategorized',
}

const DOMAIN_FILTER_VISIBLE = 5
const CARD_CATEGORIES = ['个人记忆', '技术知识', '观点讨论', '未分类'] as const

export type VaultFilter = 'all' | 'pinned' | 'feel' | string

function matchesVaultFilter(card: MemoryVaultCard, filter: VaultFilter): boolean {
  if (filter === 'all') return true
  const labels = card.topic_labels || []
  const category = card.category || '未分类'
  if (filter === 'pinned') return labels.some(t => t.toLowerCase() === 'pinned' || t === '已固定')
  if (filter === 'feel') {
    return category.toLowerCase().includes('feel')
      || labels.some(t => t.toLowerCase().includes('feel'))
  }
  if (CARD_CATEGORIES.includes(filter as typeof CARD_CATEGORIES[number])) {
    return category === filter
  }
  return labels.includes(filter)
}

function VaultSliceCard({
  card,
  onSelect,
}: {
  card: MemoryVaultCard
  onSelect: (id: string) => void
}) {
  const { t } = useT()
  const tags = (card.topic_labels || []).slice(0, 4)
  const preview = card.summary || ''
  const category = card.category || '未分类'
  const categoryLabel = CATEGORY_LABEL_KEYS[category] ? t(CATEGORY_LABEL_KEYS[category]) : category

  return (
    <div className="memory-card vault-slice-card" onClick={() => onSelect(card.id)}>
      <div className="card-top">
        <span className="tag-pill tag-pill-ref">{categoryLabel}</span>
      </div>
      <div className="card-title">{card.title || card.id}</div>
      {preview && preview !== card.title && (
        <div className="card-content">{preview}</div>
      )}
      {tags.length > 0 && (
        <div className="card-tags">
          {tags.map(tag => (
            <span key={tag} className="tag-pill">{tag}</span>
          ))}
        </div>
      )}
      <div className="card-footer">
        <button
          type="button"
          className="detail-btn"
          onClick={e => { e.stopPropagation(); onSelect(card.id) }}
        >
          {t('common.viewDetails')}
        </button>
      </div>
    </div>
  )
}

function ChainCardRow({
  chain,
  filter,
  onSelectCard,
}: {
  chain: MemoryVaultChain
  filter: VaultFilter
  onSelectCard: (id: string) => void
}) {
  const cards = useMemo(
    () => (chain.cards || []).filter(c => matchesVaultFilter(c, filter)),
    [chain.cards, filter],
  )
  const containerRef = useRef<HTMLDivElement>(null)
  const [rowGroups, setRowGroups] = useState<MemoryVaultCard[][]>([])

  const remeasure = useCallback(() => {
    const root = containerRef.current
    if (!root || !cards.length) {
      setRowGroups(cards.length ? [cards] : [])
      return
    }
    const slots = Array.from(root.querySelectorAll<HTMLElement>('[data-chain-card]'))
    if (slots.length !== cards.length) return

    const groups: MemoryVaultCard[][] = []
    let currentTop = slots[0]?.offsetTop ?? 0
    let current: MemoryVaultCard[] = [cards[0]]

    for (let i = 1; i < cards.length; i++) {
      const top = slots[i]?.offsetTop ?? currentTop
      if (top === currentTop) {
        current.push(cards[i])
      } else {
        groups.push(current)
        current = [cards[i]]
        currentTop = top
      }
    }
    groups.push(current)
    setRowGroups(prev => {
      const prevKey = prev.map(r => r.map(c => c.id).join(',')).join('|')
      const nextKey = groups.map(r => r.map(c => c.id).join(',')).join('|')
      return prevKey === nextKey ? prev : groups
    })
  }, [cards])

  useLayoutEffect(() => {
    remeasure()
  }, [remeasure])

  useEffect(() => {
    const root = containerRef.current
    if (!root) return
    let width = root.clientWidth
    const ro = new ResizeObserver(() => {
      const next = root.clientWidth
      if (next !== width) {
        width = next
        remeasure()
      }
    })
    ro.observe(root)
    return () => ro.disconnect()
  }, [remeasure, cards.length])

  if (!cards.length) return null

  const layoutReady = rowGroups.length > 0

  return (
    <div className="vault-chain-row">
      {(chain.cards?.length ?? 0) > 0 && chain.title && (
        <div className="vault-chain-row-label">{chain.title}</div>
      )}
      {!layoutReady ? (
        <div ref={containerRef} className="vault-chain-card-track vault-chain-card-track-measure">
          {cards.map(card => (
            <div key={card.id} data-chain-card className="vault-chain-card-slot">
              <VaultSliceCard card={card} onSelect={onSelectCard} />
            </div>
          ))}
        </div>
      ) : (
        <div ref={containerRef} className="vault-chain-wrap-flow">
          {rowGroups.map((row, rowIndex) => (
            <Fragment key={row.map(c => c.id).join('-')}>
              {rowIndex > 0 && (
                <div className="vault-chain-row-bridge" aria-hidden>
                  <span className="vault-chain-bridge-arrow" />
                </div>
              )}
              <div className="vault-chain-card-track">
                {row.map((card, cardIndex) => (
                  <Fragment key={card.id}>
                    {cardIndex > 0 && <div className="vault-chain-connector" aria-hidden />}
                    <div data-chain-card className="vault-chain-card-slot">
                      <VaultSliceCard card={card} onSelect={onSelectCard} />
                    </div>
                  </Fragment>
                ))}
              </div>
            </Fragment>
          ))}
        </div>
      )}
    </div>
  )
}

export function GroupVaultView({
  vault,
  loading,
  groupLabel,
  filter,
  domainsExpanded,
  collectionSuggestions,
  onFilterChange,
  onToggleDomainsExpanded,
  onBack,
  onSelectCard,
  onRetrySlice,
  onBackfillSlice,
  onCollectionUpdated,
  slicing,
  backfillLoading,
  sliceBackfillBusy,
}: {
  vault: MemoryGroupVault | null
  loading: boolean
  groupLabel: string
  filter: VaultFilter
  domainsExpanded: boolean
  collectionSuggestions?: string[]
  onFilterChange: (f: VaultFilter) => void
  onToggleDomainsExpanded: (expanded: boolean) => void
  onBack: () => void
  onSelectCard: (id: string) => void
  onRetrySlice: (chainId: string) => void
  onBackfillSlice: () => void
  onCollectionUpdated?: () => void | Promise<void>
  slicing: string | null
  backfillLoading?: boolean
  sliceBackfillBusy?: boolean
}) {
  const { t } = useT()
  const [collectionEdit, setCollectionEdit] = useState('')
  const [savingCollection, setSavingCollection] = useState(false)
  const [collectionMsg, setCollectionMsg] = useState('')

  useEffect(() => {
    setCollectionEdit((vault?.group.collection || '').trim())
    setCollectionMsg('')
  }, [vault?.group.id, vault?.group.collection])
  const domains = useMemo(() => {
    const set = new Set<string>()
    for (const chain of vault?.chains || []) {
      for (const card of chain.cards || []) {
        for (const d of card.topic_labels || []) set.add(d)
      }
    }
    return Array.from(set).sort()
  }, [vault])

  const visibleDomains = useMemo(() => {
    const base = domainsExpanded ? domains : domains.slice(0, DOMAIN_FILTER_VISIBLE)
    if (
      filter !== 'all' && filter !== 'pinned' && filter !== 'feel'
      && !CARD_CATEGORIES.includes(filter as typeof CARD_CATEGORIES[number])
      && domains.includes(filter) && !base.includes(filter)
    ) {
      return [...base, filter]
    }
    return base
  }, [domains, domainsExpanded, filter])

  const hiddenDomainCount = Math.max(0, domains.length - DOMAIN_FILTER_VISIBLE)

  const contextHeroes = useMemo(() => {
    return (vault?.chains || [])
      .filter(ch => (ch.context_tail?.turns?.length ?? 0) > 0)
  }, [vault])

  const hasVisibleCards = useMemo(() => {
    return (vault?.chains || []).some(ch =>
      (ch.cards || []).some(c => matchesVaultFilter(c, filter)),
    )
  }, [vault, filter])

  const collectionDirty = useMemo(() => {
    const current = (vault?.group.collection || '').trim()
    return collectionEdit.trim() !== current
  }, [vault?.group.collection, collectionEdit])

  async function handleSaveCollection() {
    if (!vault || savingCollection || !collectionDirty) return
    setSavingCollection(true)
    setCollectionMsg('')
    try {
      await api.patchGroupCollection(vault.group.id, collectionEdit.trim())
      setCollectionMsg(t('common.saved'))
      await onCollectionUpdated?.()
    } catch (e: unknown) {
      setCollectionMsg(e instanceof Error ? e.message : t('common.saveFailed'))
    } finally {
      setSavingCollection(false)
    }
  }

  if (loading && !vault) {
    return (
      <>
        <div className="memory-vault-group-head">
          <button type="button" className="memory-vault-back" onClick={onBack}>
            {t('memories.back')}
          </button>
          <h2 className="memory-vault-group-title">{groupLabel}</h2>
        </div>
        <div className="loading-text">{t('memories.loadingGroup')}</div>
      </>
    )
  }

  if (!vault) {
    return <div className="loading-text">{t('memories.groupNotFound')}</div>
  }

  return (
    <>
      <div className="memory-vault-group-head">
        <button type="button" className="memory-vault-back" onClick={onBack}>
          {t('memories.back')}
        </button>
        <h2 className="memory-vault-group-title">{vault.group.label}</h2>
        <div className="memory-vault-group-sub">
          {t('common.memoriesCount', { n: vault.group.memory_count ?? 0 })}
          {vault.group.source_ref ? ` · ${vault.group.source_ref}` : ''}
        </div>
        <div className="memory-vault-collection-row">
          <label className="memory-vault-collection-field">
            <span className="memory-vault-collection-label">{t('memories.collection')}</span>
            <input
              className="import-input memory-vault-collection-input"
              list="memory-vault-collection-suggestions"
              value={collectionEdit}
              placeholder={t('memories.collectionPlaceholder')}
              onChange={e => {
                setCollectionEdit(e.target.value)
                setCollectionMsg('')
              }}
              onKeyDown={e => {
                if (e.key === 'Enter') {
                  e.preventDefault()
                  void handleSaveCollection()
                }
              }}
            />
            <datalist id="memory-vault-collection-suggestions">
              {(collectionSuggestions || []).map(name => (
                <option key={name} value={name} />
              ))}
            </datalist>
          </label>
          <button
            type="button"
            className="detail-action-btn"
            disabled={!collectionDirty || savingCollection}
            onClick={() => { void handleSaveCollection() }}
          >
            {savingCollection ? t('import.savingStyle') : t('common.save')}
          </button>
          {collectionMsg && <span className="memory-vault-collection-msg">{collectionMsg}</span>}
        </div>
        <button
          type="button"
          className="filter-btn memory-vault-backfill-btn"
          disabled={backfillLoading || sliceBackfillBusy}
          onClick={onBackfillSlice}
        >
          {sliceBackfillBusy ? t('memories.backfillInProgress') : t('memories.backfillSlice')}
        </button>
      </div>

      <div className="filter-bar vault-filter-bar">
        {([
          ['all', t('common.all')],
          ['pinned', t('common.pinned')],
          ['feel', t('memories.filterFeel')],
        ] as const).map(([key, label]) => (
          <button
            key={key}
            type="button"
            className={`filter-btn${filter === key ? ' active' : ''}`}
            onClick={() => onFilterChange(key)}
          >
            {label}
          </button>
        ))}
        {visibleDomains.map(d => (
          <button
            key={d}
            type="button"
            className={`filter-btn filter-btn-domain${filter === d ? ' active' : ''}`}
            onClick={() => onFilterChange(d)}
          >
            {d}
          </button>
        ))}
        {hiddenDomainCount > 0 && !domainsExpanded && (
          <button
            type="button"
            className="filter-btn filter-btn-more"
            onClick={() => onToggleDomainsExpanded(true)}
          >
            {t('common.moreDomains', { n: hiddenDomainCount })}
          </button>
        )}
        {domainsExpanded && domains.length > DOMAIN_FILTER_VISIBLE && (
          <button
            type="button"
            className="filter-btn filter-btn-more"
            onClick={() => onToggleDomainsExpanded(false)}
          >
            {t('common.collapse')}
          </button>
        )}
        <span className="vault-filter-divider" aria-hidden />
        {CARD_CATEGORIES.map(cat => (
          <button
            key={cat}
            type="button"
            className={`filter-btn filter-btn-category${filter === cat ? ' active' : ''}`}
            onClick={() => onFilterChange(cat)}
          >
            {CATEGORY_LABEL_KEYS[cat] ? t(CATEGORY_LABEL_KEYS[cat]) : cat}
          </button>
        ))}
      </div>

      {contextHeroes.length > 0 && (
        <div className="vault-context-heroes">
          {contextHeroes.map(ch => (
            <div key={ch.id} className="vault-context-hero">
              <div className="vault-context-hero-label">
                {t('memories.continueContext')}
                {ch.title ? ` · ${ch.title}` : ''}
              </div>
              <div className="vault-context-hero-body">
                {(ch.context_tail?.turns || []).map(turn => (
                  <div key={turn.index} className="vault-context-hero-turn">
                    <span className="memory-continuation-role">{turn.role}</span>
                    <span>{turn.content}</span>
                  </div>
                ))}
              </div>
              {(ch.slice_status === 'pending' || ch.slice_status === 'running' || ch.slice_status === 'failed') && (
                <div className="vault-context-hero-actions">
                  <span className="vault-slice-hint">
                    {ch.slice_status === 'failed' ? (ch.slice_error || t('memories.sliceFailed')) : t('memories.slicing')}
                  </span>
                  {ch.slice_status === 'failed' && (
                    <button
                      type="button"
                      className="detail-action-btn"
                      disabled={slicing === ch.id}
                      onClick={() => onRetrySlice(ch.id)}
                    >
                      {slicing === ch.id ? t('memories.retrying') : t('memories.reslice')}
                    </button>
                  )}
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {!hasVisibleCards ? (
        <div className="loading-text">
          {(vault.chains || []).some(ch => (ch.cards?.length ?? 0) > 0)
            ? t('memories.noMatchingCards')
            : t('memories.noCardsInGroup')}
        </div>
      ) : (
        <div className="vault-chain-rows">
          {(vault.chains || []).map(chain => (
            <ChainCardRow
              key={chain.id}
              chain={chain}
              filter={filter}
              onSelectCard={onSelectCard}
            />
          ))}
        </div>
      )}
    </>
  )
}
