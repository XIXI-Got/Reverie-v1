import { Fragment, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import {
  api,
  type MemoryGroupContinuation,
  type MemoryGroupSummary,
  type MemoryGroupVault,
  type MemoryVaultCard,
  type MemoryVaultChain,
  type MemoryVaultTurn,
} from '../lib/api'
import { MemoryCardDetail } from './MemoryCardDetail'
import { ImportMemoryPanel } from './ImportMemoryPanel'
import { setLastMemoryGroupId } from '../lib/memoryGroupPrefs'
import { useT } from '../contexts/LanguageContext'

const CATEGORY_LABEL_KEYS: Record<string, string> = {
  '个人记忆': 'memories.categoryPersonal',
  '技术知识': 'memories.categoryTech',
  '观点讨论': 'memories.categoryOpinion',
  '未分类': 'memories.uncategorized',
}

const DOMAIN_FILTER_VISIBLE = 5
const CARD_CATEGORIES = ['个人记忆', '技术知识', '观点讨论', '未分类'] as const

type View =
  | { kind: 'list' }
  | { kind: 'group'; groupId: string; label: string }

type VaultFilter = 'all' | 'pinned' | 'feel' | string

type Props = {
  initialGroupId?: string | null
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
  const raw = (group.preview || group.source_ref || '').trim()
  if (!raw) return '—'
  return raw.length > 140 ? `${raw.slice(0, 139)}…` : raw
}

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
  const count = group.memory_count ?? group.chain_count ?? 0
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
          <span className="memory-group-bar-title">{group.label}</span>
          <span className="memory-group-bar-sep">：</span>
          <span className="memory-group-bar-preview">{groupPreview(group)}</span>
        </div>
        <div className="memory-group-bar-meta">
          <span className="memory-group-bar-count">{t('common.memoriesCount', { n: count })}</span>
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

function GroupVaultView({
  vault,
  loading,
  groupLabel,
  filter,
  domainsExpanded,
  onFilterChange,
  onToggleDomainsExpanded,
  onBack,
  onSelectCard,
  onRetrySlice,
  slicing,
}: {
  vault: MemoryGroupVault | null
  loading: boolean
  groupLabel: string
  filter: VaultFilter
  domainsExpanded: boolean
  onFilterChange: (f: VaultFilter) => void
  onToggleDomainsExpanded: (expanded: boolean) => void
  onBack: () => void
  onSelectCard: (id: string) => void
  onRetrySlice: (chainId: string) => void
  slicing: string | null
}) {
  const { t } = useT()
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

export function MemoryVaultPage({ initialGroupId }: Props) {
  const { t } = useT()
  const [view, setView] = useState<View>({ kind: 'list' })
  const [groups, setGroups] = useState<MemoryGroupSummary[]>([])
  const [vault, setVault] = useState<MemoryGroupVault | null>(null)
  const [loading, setLoading] = useState(true)
  const [vaultLoading, setVaultLoading] = useState(false)
  const [error, setError] = useState('')
  const [importOpen, setImportOpen] = useState(false)
  const [batchGroupId, setBatchGroupId] = useState<string | null>(null)
  const [cardDetailId, setCardDetailId] = useState<string | null>(null)
  const [expandedGroupId, setExpandedGroupId] = useState<string | null>(null)
  const [expandLoading, setExpandLoading] = useState(false)
  const [continuationCache, setContinuationCache] = useState<Record<string, MemoryGroupContinuation>>({})
  const [filter, setFilter] = useState<VaultFilter>('all')
  const [domainsExpanded, setDomainsExpanded] = useState(false)
  const [slicing, setSlicing] = useState<string | null>(null)

  const loadGroups = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const data = await api.listMemoryGroups()
      setGroups(data.groups || [])
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : t('common.loadFailed'))
      setGroups([])
    } finally {
      setLoading(false)
    }
  }, [])

  const loadVault = useCallback(async (groupId: string) => {
    setVaultLoading(true)
    setError('')
    try {
      const data = await api.getMemoryGroupVault(groupId)
      setVault(data)
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : t('memories.loadGroupFailed'))
      setVault(null)
    } finally {
      setVaultLoading(false)
    }
  }, [])

  useEffect(() => {
    loadGroups()
  }, [loadGroups])

  useEffect(() => {
    if (!initialGroupId || !groups.length) return
    const g = groups.find(x => x.id === initialGroupId)
    if (g) openGroup(g)
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialGroupId, groups.length])

  async function openGroup(group: MemoryGroupSummary) {
    setLastMemoryGroupId(group.id)
    setFilter('all')
    setDomainsExpanded(false)
    setExpandedGroupId(null)
    setError('')
    setVault(null)
    setView({ kind: 'group', groupId: group.id, label: group.label })
    await loadVault(group.id)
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
    await loadGroups()
    setContinuationCache(prev => {
      const next = { ...prev }
      delete next[groupId]
      return next
    })
    const data = await api.listMemoryGroups()
    const found = (data.groups || []).find(x => x.id === groupId)
    if (found) await openGroup(found)
  }

  async function retrySlice(chainId: string) {
    if (!vault || slicing) return
    setSlicing(chainId)
    setError('')
    try {
      await api.sliceChain(chainId, true)
      for (let i = 0; i < 120; i++) {
        const updated = await api.getMemoryGroupVault(vault.group.id)
        const chain = (updated.chains || []).find(c => c.id === chainId)
        if (chain?.slice_status === 'done') {
          setVault(updated)
          setContinuationCache(prev => {
            const next = { ...prev }
            delete next[vault.group.id]
            return next
          })
          return
        }
        if (chain?.slice_status === 'failed') {
          setVault(updated)
          setError(chain.slice_error || t('memories.sliceFailed'))
          return
        }
        await new Promise(r => setTimeout(r, 3000))
      }
      await loadVault(vault.group.id)
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : t('memories.sliceFailed'))
    } finally {
      setSlicing(null)
    }
  }

  useEffect(() => {
    if (view.kind !== 'group' || !vault) return
    const pending = (vault.chains || []).some(ch =>
      ch.slice_status === 'pending' || ch.slice_status === 'running',
    )
    if (!pending) return
    const timer = window.setInterval(() => {
      loadVault(view.groupId)
    }, 4000)
    return () => window.clearInterval(timer)
  }, [view, vault, loadVault])

  const importModal = importOpen && createPortal(
    <div className="import-modal-backdrop" onClick={() => setImportOpen(false)}>
      <div className="import-memory-modal" onClick={ev => ev.stopPropagation()}>
        <ImportMemoryPanel
          batchGroupId={batchGroupId}
          onClose={() => setImportOpen(false)}
          onImported={res => handleImported(res.memory_group_id)}
          onViewGroup={gid => {
            setImportOpen(false)
            const g = groups.find(x => x.id === gid)
            if (g) openGroup(g)
            else loadGroups()
          }}
        />
      </div>
    </div>,
    document.body,
  )

  return (
    <div className="memory-vault-page">
      {error && <div className="chat-error memory-vault-error">{error}</div>}

      {view.kind === 'list' && (
        <>
          <div className="filter-bar">
            <button type="button" className="filter-btn active">{t('common.all')}</button>
            <button type="button" className="filter-btn filter-btn-seed" onClick={() => setImportOpen(true)}>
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
              {groups.map(g => (
                <MemoryGroupBar
                  key={g.id}
                  group={g}
                  expanded={expandedGroupId === g.id}
                  expanding={expandLoading && expandedGroupId === g.id}
                  continuation={continuationCache[g.id] ?? null}
                  onToggleExpand={e => toggleExpand(g, e)}
                  onOpen={() => openGroup(g)}
                />
              ))}
            </div>
          )}
        </>
      )}

      {view.kind === 'group' && (
        <GroupVaultView
          vault={vault}
          loading={vaultLoading}
          groupLabel={view.label}
          filter={filter}
          domainsExpanded={domainsExpanded}
          onFilterChange={setFilter}
          onToggleDomainsExpanded={setDomainsExpanded}
          onBack={() => {
            setView({ kind: 'list' })
            setVault(null)
            setFilter('all')
          }}
          onSelectCard={setCardDetailId}
          onRetrySlice={retrySlice}
          slicing={slicing}
        />
      )}

      {importModal}

      {cardDetailId && (
        <MemoryCardDetail
          cardId={cardDetailId}
          onClose={() => setCardDetailId(null)}
        />
      )}
    </div>
  )
}
