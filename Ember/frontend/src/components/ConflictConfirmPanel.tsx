import { useState } from 'react'
import { toast } from 'sonner'
import { api, type ConflictReportEntry } from '../lib/api'
import { useT } from '../contexts/LanguageContext'

export function ConflictConfirmPanel({
  conflicts,
  sessionId,
  onCardSelect,
  onConfirmed,
  onClose,
}: {
  conflicts: ConflictReportEntry[]
  sessionId: string
  onCardSelect?: (cardId: string) => void
  onConfirmed?: () => void
  onClose?: () => void
}) {
  const { t } = useT()
  const [acting, setActing] = useState<string | null>(null)

  async function confirmPreferred(entry: ConflictReportEntry, cardId: string) {
    if (!sessionId || acting) return
    setActing(cardId)
    try {
      await api.confirmFact({
        session_id: sessionId,
        refs: entry.refs ?? [],
        conclusion: t('conflicts.userPreferred'),
        preferred_ref: { card_id: cardId },
      })
      toast.success(t('conflicts.confirmed'))
      onConfirmed?.()
    } catch (e: unknown) {
      toast.error(e instanceof Error ? e.message : t('common.operationFailed'))
    } finally {
      setActing(null)
    }
  }

  return (
    <div className="conflict-confirm-panel">
      <div className="conflict-confirm-head">
        <h3 className="conflict-confirm-title">{t('conflicts.panelTitle')}</h3>
        {onClose && (
          <button type="button" className="modal-close" onClick={onClose}>?</button>
        )}
      </div>
      <p className="config-hint">{t('conflicts.panelHint')}</p>
      {conflicts.map((entry, idx) => {
        const refs = (entry.refs ?? []).filter(r => r.card_id)
        return (
          <div key={`${entry.entity_key}-${idx}`} className="conflict-confirm-item">
            <div className="conflict-report-head">
              <span className="conflict-report-entity">{entry.entity_key || t('conflicts.unknownEntity')}</span>
              {typeof entry.score === 'number' && (
                <span className="conflict-report-score">{entry.score.toFixed(2)}</span>
              )}
            </div>
            {entry.reason && <div className="conflict-report-reason">{entry.reason}</div>}
            <div className="conflict-confirm-refs">
              {refs.map(r => (
                <div key={r.card_id} className="conflict-confirm-ref-row">
                  <button
                    type="button"
                    className="detail-action-btn"
                    onClick={() => r.card_id && onCardSelect?.(r.card_id)}
                  >
                    {t('conflicts.viewCard', { id: r.card_id!.slice(0, 8) })}
                  </button>
                  <button
                    type="button"
                    className="config-btn config-btn-sm"
                    disabled={acting === r.card_id}
                    onClick={() => r.card_id && void confirmPreferred(entry, r.card_id)}
                  >
                    {acting === r.card_id ? '��' : t('conflicts.preferThis')}
                  </button>
                </div>
              ))}
            </div>
          </div>
        )
      })}
    </div>
  )
}
