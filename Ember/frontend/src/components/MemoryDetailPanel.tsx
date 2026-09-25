import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { api, type MemoryListItem, type MemoryDetailResponse } from '../lib/api'
import { queryKeys, useMemoryQuery } from '../lib/queries'
import { timeAgo, formatDate, importanceDots, ScoreBars } from '../lib/memoryUi'
import { useT } from '../contexts/LanguageContext'

export function MemoryDetail({
  memory,
  onClose,
  onNavigate,
  onUpdated,
  variant = 'modal',
  hideTraceActions = false,
}: {
  memory: MemoryListItem
  onClose: () => void
  onNavigate: (id: string) => void
  onUpdated: () => void
  variant?: 'modal' | 'embedded'
  hideTraceActions?: boolean
}) {
  const item = memory
  const { t } = useT()
  const queryClient = useQueryClient()
  const { data: detail, isLoading: loading, refetch: reload } = useMemoryQuery(item.id)
  const [acting, setActing] = useState(false)

  async function handleTrace(fields: Record<string, unknown>) {
    setActing(true)
    try {
      await api.trace({ card_id: item.id, ...fields })
      await reload()
      queryClient.invalidateQueries({ queryKey: queryKeys.memories })
      onUpdated()
    } catch (e: unknown) {
      toast.error(e instanceof Error ? e.message : t('common.operationFailed'))
    } finally {
      setActing(false)
    }
  }

  const meta = (detail ?? item) as MemoryDetailResponse & MemoryListItem
  const content = detail?.content ?? item.content ?? item.content_preview ?? ''
  const topicLabels = meta.topic_labels ?? item.topic_labels ?? meta.tags ?? []
  const category =
    meta.category ||
    (Array.isArray(meta.domain) && meta.domain[0] ? String(meta.domain[0]) : item.category)
  const relations = (detail?.relations ?? []) as Array<{ target_id: string; name: string; reason?: string }>
  const memType = meta.type ?? item.type ?? item.source_type
  const icon = meta.pinned ? '📌' : memType === 'chain' ? '🔗' : '💭'
  const displayTitle = meta.title || meta.name || item.title || item.content_preview?.slice(0, 40) || item.id

  const infoItems = [
    { label: t('memoryDetail.createdAt'), val: formatDate(meta.created ?? meta.last_active ?? item.created_at) },
    { label: t('memoryDetail.lastActive'), val: timeAgo(meta.last_active ?? item.last_accessed, t('memories.justNow')) },
    { label: t('memoryDetail.activationCount'), val: `${meta.activation_count ?? 1} ${t('common.timesUnit')}` },
    { label: t('memoryDetail.importance'), val: importanceDots(
      (meta.importance ?? item.importance ?? 0.5) > 1
        ? (meta.importance ?? item.importance ?? 5) / 10
        : (meta.importance ?? item.importance ?? 0.5)
    ) },
  ]
  if (category) {
    infoItems.splice(1, 0, { label: t('memories.categoryField'), val: category })
  }
  if (meta.chain_id || item.chain_id) {
    infoItems.push({
      label: t('memories.chainField'),
      val: meta.chain_id || item.chain_id || '',
    })
  }

  const inner = (
    <>
        <div className="modal-header">
          <button className="modal-close" onClick={onClose}>✕</button>
          <span className="modal-icon">{icon}</span>
          <div className="modal-title">{displayTitle}</div>
          <div className="modal-badges">
            {meta.pinned && <span className="m-badge m-badge-state">{t('memoryDetail.badgePinned')}</span>}
            {category && <span className="m-badge m-badge-domain">{category}</span>}
            {meta.ref && (
              <span className="m-badge m-badge-domain">ref:{meta.ref}</span>
            )}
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

              {topicLabels.length > 0 && (
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 5, marginBottom: 14 }}>
                  {(topicLabels as string[]).map(tag => (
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
