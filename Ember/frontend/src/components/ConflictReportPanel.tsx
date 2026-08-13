import { useQuery } from '@tanstack/react-query'
import { api } from '../lib/api'
import { useT } from '../contexts/LanguageContext'
import { EmptyBlock, ErrorBlock, LoadingBlock } from './ui/AsyncState'

const TYPE_LABEL_KEYS: Record<string, string> = {
  fact_conflict: 'conflicts.typeFact',
  timeline_conflict: 'conflicts.typeTimeline',
  intent_change: 'conflicts.typeIntent',
  duplicate_redundant: 'conflicts.typeDuplicate',
  state_transition: 'conflicts.typeState',
}

export function ConflictReportPanel() {
  const { t } = useT()
  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ['conflict-report'],
    queryFn: () => api.getConflictReport(),
  })

  const entries = (data?.entries ?? []).filter(
    (e: { status?: string; type?: string }) =>
      e.status === 'open' && e.type !== 'state_transition' && e.type !== 'duplicate_redundant',
  )

  if (isLoading) return <LoadingBlock label={t('conflicts.loading')} />
  if (isError) return <ErrorBlock label={t('conflicts.loadFailed')} onRetry={() => refetch()} />

  if (!entries.length) {
    return <EmptyBlock label={t('conflicts.empty')} />
  }

  return (
    <div className="conflict-report-list">
      {entries.map((entry: {
        type?: string
        entity_key?: string
        score?: number
        reason?: string
        refs?: Array<{ card_id?: string }>
      }, idx: number) => {
        const typeKey = TYPE_LABEL_KEYS[entry.type ?? ''] ?? 'conflicts.typeUnknown'
        const refs = (entry.refs ?? [])
          .map(r => r.card_id)
          .filter(Boolean)
          .join(', ')
        return (
          <div key={`${entry.entity_key}-${idx}`} className="conflict-report-item">
            <div className="conflict-report-head">
              <span className="conflict-report-type">{t(typeKey)}</span>
              {entry.entity_key && (
                <span className="conflict-report-entity">{entry.entity_key}</span>
              )}
              {typeof entry.score === 'number' && (
                <span className="conflict-report-score">{entry.score.toFixed(2)}</span>
              )}
            </div>
            {entry.reason && <div className="conflict-report-reason">{entry.reason}</div>}
            {refs && (
              <div className="conflict-report-refs">
                {t('conflicts.refs')}: {refs}
              </div>
            )}
          </div>
        )
      })}
    </div>
  )
}
