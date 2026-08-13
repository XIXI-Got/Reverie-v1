import { useCallback, useEffect, useState } from 'react'
import { api, type MemoryCardDetail as MemoryCardDetailType } from '../lib/api'
import { useT } from '../contexts/LanguageContext'
import { cardTimeIso, displayTopicLabels, looksLikeDialogueBody, resolveCardBodyText, formatImportance01, timeAgo } from '../lib/memoryUi'

type Props = {
  cardId: string
  onClose: () => void
  onStartFromSegment?: (segmentGroup: string) => void | Promise<void>
  starting?: boolean
  variant?: 'modal' | 'embedded'
}

const CATEGORY_LABEL_KEYS: Record<string, string> = {
  '个人记忆': 'memories.categoryPersonal',
  '工作记忆': 'memories.categoryWork',
  '技术记忆': 'memories.categoryTech',
  '未分类': 'memories.uncategorized',
  '技术知识': 'memories.categoryTech',
  '观点讨论': 'memories.categoryWork',
}

function normalizeCardCategory(category: string | undefined): string {
  const raw = (category || '未分类').trim()
  if (raw === '技术知识') return '技术记忆'
  if (raw === '观点讨论') return '工作记忆'
  return raw || '未分类'
}

export function MemoryCardDetail({
  cardId,
  onClose,
  onStartFromSegment,
  starting,
  variant = 'modal',
}: Props) {
  const { t } = useT()
  const [card, setCard] = useState<MemoryCardDetailType | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const data = await api.getCard(cardId)
      setCard(data.card)
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : t('memoryCard.loadFailed'))
      setCard(null)
    } finally {
      setLoading(false)
    }
  }, [cardId, t])

  useEffect(() => {
    load()
  }, [load])

  useEffect(() => {
    if (variant !== 'modal') return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose, variant])

  const category = normalizeCardCategory(card?.category)
  const categoryLabel = CATEGORY_LABEL_KEYS[category]
    ? t(CATEGORY_LABEL_KEYS[category])
    : category
  const tags = displayTopicLabels(card?.topic_labels, category).slice(0, 6)
  const when = cardTimeIso(card)
  const impLabel = formatImportance01(card?.importance)
  const excerpt = resolveCardBodyText(card)
  const rawSummary = String(card?.summary || '').trim()
  // Live cards put the full dialogue into summary; don't show it twice as「摘要」.
  const showSummary =
    !!rawSummary &&
    !(looksLikeDialogueBody(rawSummary) && !String(card?.excerpt || '').trim())
    && rawSummary !== String(card?.excerpt || '').trim()

  const inner = (
    <>
      <div className="modal-header memory-card-detail-header">
        <button type="button" className="modal-close" onClick={onClose}>✕</button>
        <span className="modal-icon">🗂️</span>
        {card && (
          <div className="card-top memory-card-detail-top">
            <span className="va-text card-importance-i">I: {impLabel}</span>
            <span className="card-time">{timeAgo(when, t('memories.justNow'))}</span>
          </div>
        )}
        <div className="modal-title card-title memory-card-detail-title">
          {card?.title || cardId}
        </div>
        {card && (
          <div className="memory-card-detail-meta">
            <span className="filter-btn filter-btn-category active card-category-tab">
              {categoryLabel}
            </span>
            {tags.length > 0 && (
              <div className="card-tags">
                {tags.map(tag => (
                  <span key={tag} className="tag-pill">{tag}</span>
                ))}
              </div>
            )}
          </div>
        )}
      </div>
      <div className="modal-body memory-card-detail-body">
        {loading && <div className="loading-text">{t('memoryCard.loading')}</div>}
        {!loading && error && <div className="auth-err">{error}</div>}
        {!loading && card && (
          <>
            {showSummary && (
              <div className="memory-card-detail-summary-block">
                <div className="memory-card-detail-section-label">{t('memoryCard.summary')}</div>
                <div className="card-content memory-card-detail-summary">{rawSummary}</div>
              </div>
            )}
            {excerpt && (
              <div className="memory-card-detail-body-block">
                <div className="memory-card-detail-section-label">{t('memoryCard.body')}</div>
                <div className="content-box memory-card-detail-excerpt">{excerpt}</div>
              </div>
            )}
            {card.beats && card.beats.length > 0 && (
              <div className="memory-card-detail-beats">
                <div className="relations-title">{t('memoryCard.plotPoints')}</div>
                <ul>
                  {card.beats.map(b => (
                    <li key={b.node_index}>
                      <span className="memory-card-beat-node">{t('common.nodeLabel', { n: b.node_index ?? 0 })}</span>
                      {b.note}
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {variant === 'embedded' && (
              <div className="detail-actions">
                <button type="button" className="detail-action-btn" onClick={onClose}>
                  {t('common.close')}
                </button>
              </div>
            )}
            {variant === 'modal' && (
              <div className="detail-actions">
                {onStartFromSegment && card.segment_group && (
                  <button
                    type="button"
                    className="detail-action-btn memory-card-start-chat"
                    disabled={starting}
                    onClick={() => onStartFromSegment(card.segment_group!)}
                  >
                    {starting ? t('memoryCard.creating') : t('memoryCard.startFromSegment')}
                  </button>
                )}
                <button type="button" className="detail-action-btn" onClick={onClose}>
                  {t('common.close')}
                </button>
              </div>
            )}
          </>
        )}
      </div>
    </>
  )

  if (variant === 'embedded') {
    return (
      <aside className="memory-detail-sidebar">
        <div className="memory-detail-sidebar-inner modal-panel embedded">
          {inner}
        </div>
      </aside>
    )
  }

  return (
    <div className="modal-backdrop memory-card-detail-backdrop" onClick={onClose}>
      <div className="modal-panel memory-card-detail-panel" onClick={e => e.stopPropagation()}>
        {inner}
      </div>
    </div>
  )
}
