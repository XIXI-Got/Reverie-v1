import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { api, type BucketMeta, type MemoryDetailResponse } from '../lib/api'
import { queryKeys, useMemoryQuery } from '../lib/queries'
import { timeAgo, formatDate, importanceDots, ScoreBars } from '../lib/memoryUi'
import { useT } from '../contexts/LanguageContext'

export function MemoryDetail({
  bucket,
  onClose,
  onNavigate,
  onUpdated,
  variant = 'modal',
  hideTraceActions = false,
}: {
  bucket: BucketMeta
  onClose: () => void
  onNavigate: (id: string) => void
  onUpdated: () => void
  variant?: 'modal' | 'embedded'
  hideTraceActions?: boolean
}) {
  const { t } = useT()
  const queryClient = useQueryClient()
  const { data: detail, isLoading: loading, refetch: reload } = useMemoryQuery(bucket.id)
  const [acting, setActing] = useState(false)

  async function handleTrace(fields: Record<string, unknown>) {
    setActing(true)
    try {
      await api.trace({ bucket_id: bucket.id, ...fields })
      await reload()
      queryClient.invalidateQueries({ queryKey: queryKeys.buckets })
      onUpdated()
    } catch (e: unknown) {
      toast.error(e instanceof Error ? e.message : t('common.operationFailed'))
    } finally {
      setActing(false)
    }
  }

  const meta = (detail ?? bucket) as MemoryDetailResponse & BucketMeta
  const content = detail?.content ?? bucket.content ?? bucket.content_preview ?? ''
  const v = meta.valence ?? bucket.valence ?? 0.5
  const a = meta.arousal ?? bucket.arousal ?? 0.3
  const vPos = Math.round(v * 100)
  const aPos = Math.round(a * 100)
  const vWord = v >= 0.65 ? t('memoryDetail.valencePositive') : v <= 0.35 ? t('memoryDetail.valenceNegative') : t('memoryDetail.valenceNeutral')
  const aWord = a >= 0.6  ? t('memoryDetail.arousalHigh')   : a <= 0.3  ? t('memoryDetail.arousalLow')   : t('memoryDetail.arousalNormal')

  const tags      = meta.tags ?? bucket.tags ?? []
  const domain    = meta.domain ?? bucket.domain ?? []
  const relations = (detail?.relations ?? []) as Array<{ target_id: string; name: string; reason?: string }>
  const memType   = meta.type ?? bucket.type ?? bucket.source_type
  const icon      = meta.pinned ? '📌' : memType === 'feel' ? '🫧' : meta.digested ? '🌿' : '💭'

  const infoItems = [
    { label: t('memoryDetail.createdAt'), val: formatDate(meta.created ?? meta.last_active ?? bucket.created_at) },
    { label: t('memoryDetail.lastActive'), val: timeAgo(meta.last_active ?? bucket.last_accessed, t('memories.justNow')) },
    { label: t('memoryDetail.activationCount'), val: `${meta.activation_count ?? 1} ${t('common.timesUnit')}` },
    { label: t('memoryDetail.importance'), val: importanceDots(
      (meta.importance ?? bucket.importance ?? 0.5) > 1
        ? (meta.importance ?? bucket.importance ?? 5) / 10
        : (meta.importance ?? bucket.importance ?? 0.5)
    ) },
  ]

  const inner = (
    <>
        <div className="modal-header">
          <button className="modal-close" onClick={onClose}>✕</button>
          <span className="modal-icon">{icon}</span>
          <div className="modal-title">
            {meta.name ?? bucket.content_preview?.slice(0, 40) ?? bucket.id}
          </div>
          <div className="modal-badges">
            {meta.pinned   && <span className="m-badge m-badge-state">{t('memoryDetail.badgePinned')}</span>}
            {meta.resolved && <span className="m-badge m-badge-state">{t('memoryDetail.badgeResolved')}</span>}
            {meta.digested && <span className="m-badge m-badge-state">{t('memoryDetail.badgeDigested')}</span>}
            {meta.ref && (
              <span className="m-badge m-badge-domain">ref:{meta.ref}</span>
            )}
            {(domain as string[]).map(d => (
              <span key={d} className="m-badge m-badge-domain">{d}</span>
            ))}
          </div>
        </div>

        <div className="modal-body">
          {loading ? (
            <>
              <div className="skeleton" style={{ height: 44, borderRadius: 10, marginBottom: 9 }} />
              <div className="skeleton" style={{ height: 44, borderRadius: 10, marginBottom: 14 }} />
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8, marginBottom: 14 }}>
                {[0,1,2,3].map(i => <div key={i} className="skeleton" style={{ height: 52, borderRadius: 9 }} />)}
              </div>
              <div className="skeleton" style={{ height: 160, borderRadius: 12 }} />
            </>
          ) : (
            <>
              <div className="mood-row">
                <span className="mood-lbl">{t('memoryDetail.mood')}</span>
                <div className="mood-track">
                  <div className="mood-marker" style={{ left: `${vPos}%` }} />
                </div>
                <span className="mood-word">{vWord}</span>
              </div>
              <div className="mood-row">
                <span className="mood-lbl">{t('memoryDetail.intensity')}</span>
                <div className="mood-track arousal">
                  <div className="mood-marker" style={{ left: `${aPos}%`, borderColor: 'var(--ink-dim)' }} />
                </div>
                <span className="mood-word">{aWord}</span>
              </div>

              <div className="info-grid">
                {infoItems.map(it => (
                  <div key={it.label} className="info-cell">
                    <div className="info-cell-lbl">{it.label}</div>
                    <div className="info-cell-val">{it.val}</div>
                  </div>
                ))}
              </div>

              {(meta.custom_scores || detail?.custom_scores) && (
                <ScoreBars scores={(meta.custom_scores || detail?.custom_scores) as Record<string, unknown>} />
              )}

              {tags.length > 0 && (
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 5, marginBottom: 14 }}>
                  {(tags as string[]).map(tag => (
                    <span key={tag} className="m-badge m-badge-tag">{tag}</span>
                  ))}
                </div>
              )}

              {content && (
                <div className="content-box">{content}</div>
              )}

              {relations.length > 0 && (
                <div className="relations-section">
                  <div className="relations-title">{t('memoryDetail.relatedMemories')}</div>
                  {relations.map(r => (
                    <button
                      key={r.target_id}
                      type="button"
                      className="relation-item relation-item-btn"
                      onClick={() => onNavigate(r.target_id)}
                    >
                      <span className="relation-name">{r.name}</span>
                      {r.reason && <span className="relation-reason">{r.reason}</span>}
                    </button>
                  ))}
                </div>
              )}

              {!hideTraceActions && (
              <div className="detail-actions">
                <button
                  type="button"
                  className="detail-action-btn"
                  disabled={acting}
                  onClick={() => handleTrace({ pinned: meta.pinned ? 0 : 1 })}
                >
                  {meta.pinned ? t('memoryDetail.unpin') : t('memoryDetail.pin')}
                </button>
                <button
                  type="button"
                  className="detail-action-btn"
                  disabled={acting}
                  onClick={() => handleTrace({ resolved: meta.resolved ? 0 : 1 })}
                >
                  {meta.resolved ? t('memoryDetail.reactivate') : t('memoryDetail.markResolved')}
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
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-panel" onClick={e => e.stopPropagation()}>
        {inner}
      </div>
    </div>
  )
}
