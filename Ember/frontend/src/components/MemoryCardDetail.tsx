import { useCallback, useEffect, useState } from 'react'
import { api, type MemoryCardDetail as MemoryCardDetailType } from '../lib/api'
import { useT } from '../contexts/LanguageContext'

type Props = {
  cardId: string
  onClose: () => void
  onStartFromSegment?: (segmentGroup: string) => void | Promise<void>
  starting?: boolean
}

export function MemoryCardDetail({ cardId, onClose, onStartFromSegment, starting }: Props) {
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
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  return (
    <div className="modal-backdrop memory-card-detail-backdrop" onClick={onClose}>
      <div className="modal-panel memory-card-detail-panel" onClick={e => e.stopPropagation()}>
        <div className="modal-header">
          <button type="button" className="modal-close" onClick={onClose}>✕</button>
          <span className="modal-icon">🗂️</span>
          <div className="modal-title">{card?.title || cardId}</div>
          {card && (
            <div className="modal-badges">
              {card.category && (
                <span className="m-badge m-badge-domain">{card.category}</span>
              )}
              {(card.topic_labels || []).map(tag => (
                <span key={tag} className="m-badge m-badge-tag">{tag}</span>
              ))}
            </div>
          )}
        </div>
        <div className="modal-body">
          {loading && <div className="loading-text">{t('memoryCard.loading')}</div>}
          {!loading && error && <div className="auth-err">{error}</div>}
          {!loading && card && (
            <>
              {card.summary && (
                <div className="memory-card-detail-summary">{card.summary}</div>
              )}
              {card.excerpt && (
                <div className="content-box memory-card-detail-excerpt">{card.excerpt}</div>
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
            </>
          )}
        </div>
      </div>
    </div>
  )
}
