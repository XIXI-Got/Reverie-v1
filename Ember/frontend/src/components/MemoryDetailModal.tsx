import { useEffect, useState } from 'react'
import { X, Clock, Target, Hash } from 'lucide-react'
import { useT } from '../contexts/LanguageContext'
import { api } from '../lib/api'

interface MemoryDetailModalProps {
  isOpen: boolean
  onClose: () => void
  initialData: any
}

export function MemoryDetailModal({ isOpen, onClose, initialData }: MemoryDetailModalProps) {
  const { t } = useT()
  const [full, setFull] = useState<any>(null)
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    if (!isOpen || !initialData?.id) {
      setFull(null)
      return
    }
    setLoading(true)
    api.getMemory(initialData.id)
      .then((data) => setFull(data))
      .catch(() => setFull(null))
      .finally(() => setLoading(false))
  }, [isOpen, initialData?.id])

  if (!isOpen || !initialData) return null

  const data = full || initialData

  const formatDate = (time?: string) => time ? new Date(time).toLocaleString() : '—'

  const customScores = data?.custom_scores || {}
  const scoreEntries = Object.entries(customScores)

  const isChunk = !!data?.parent_id || data?.chunk_index != null

  return (
    <div className="fixed inset-0 z-[110] flex items-center justify-center bg-black/70 backdrop-blur p-4" onClick={onClose}>
      <div
        className="glass-card w-full max-w-3xl max-h-[90vh] overflow-auto"
        onClick={e => e.stopPropagation()}
      >
        <div className="sticky top-0 z-10 flex items-center justify-between px-6 py-4 border-b border-[var(--glass-border)] bg-[var(--glass-bg)]">
          <div className="flex items-center gap-3">
            <div className="font-semibold text-xl tracking-tight truncate max-w-[520px]">
              {data?.name || data?.id}
            </div>
            {data?.pinned && (
              <span className="badge badge-amber text-xs" title={t('memoryDetail.userPinnedTitle')}>
                {t('memoryDetail.userPinned')}
              </span>
            )}
          </div>
          <button onClick={onClose} className="w-9 h-9 rounded-full hover:bg-white/10 flex items-center justify-center text-reverie-text-muted">
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="p-6 space-y-6">
          <div>
            <div className="flex items-center gap-2 text-xs uppercase tracking-widest text-reverie-text-muted mb-2">
              <Hash className="w-3.5 h-3.5" /> {t('memoryDetail.fullContent')}
            </div>
            {loading && <div className="text-reverie-text-muted text-sm">{t('memoryDetail.loadingFull')}</div>}
            <div className="whitespace-pre-wrap text-sm leading-relaxed bg-black/20 border border-[var(--glass-border)] rounded-xl p-4 max-h-[320px] overflow-auto">
              {data?.content || data?.content_preview || t('memoryDetail.noContent')}
            </div>
          </div>

          <div className="grid grid-cols-2 md:grid-cols-4 gap-4 text-sm">
            <div className="glass-card p-3">
              <div className="text-xs text-reverie-text-muted flex items-center gap-1"><Target className="w-3 h-3" /> Valence / Arousal</div>
              <div className="font-mono mt-1">{data?.valence?.toFixed?.(2) ?? '—'} / {data?.arousal?.toFixed?.(2) ?? '—'}</div>
            </div>
            <div className="glass-card p-3">
              <div className="text-xs text-reverie-text-muted">{t('memoryDetail.importance')}</div>
              <div className="font-semibold mt-1">{data?.importance ?? '—'} <span className="text-xs text-reverie-text-muted">/ 10</span></div>
            </div>
            <div className="glass-card p-3">
              <div className="text-xs text-reverie-text-muted flex items-center gap-1"><Clock className="w-3 h-3" /> {t('memoryDetail.lastActive')}</div>
              <div className="mt-1 text-xs">{formatDate(data?.last_active)}</div>
            </div>
            <div className="glass-card p-3">
              <div className="text-xs text-reverie-text-muted">{t('memoryDetail.source')}</div>
              <div className="mt-1 truncate text-xs">{data?.source || '—'}</div>
            </div>
          </div>

          {isChunk && (
            <div className="glass-card p-3 text-sm border-l-4 border-amber-400">
              <div className="text-amber-400 text-xs font-medium mb-1">{t('memoryDetail.chunkNotice')}</div>
              <div>parent_id: <span className="font-mono">{data?.parent_id}</span></div>
              <div>chunk_index / chunk_count: <span className="font-mono">{data?.chunk_index} / {data?.chunk_count}</span></div>
            </div>
          )}

          <div>
            <div className="text-xs text-reverie-text-muted mb-1.5">Domain</div>
            <div className="flex flex-wrap gap-1.5">
              {(data?.domain || []).length > 0 ? data.domain.map((d: string, i: number) => (
                <span key={i} className="badge badge-purple">{d}</span>
              )) : <span className="text-reverie-text-muted text-xs">{t('common.none')}</span>}
            </div>
          </div>

          <div>
            <div className="text-xs text-reverie-text-muted mb-2">{t('memoryDetail.customScoresTitle')}</div>
            {scoreEntries.length > 0 ? (
              <div className="grid grid-cols-2 sm:grid-cols-3 gap-2 text-sm">
                {scoreEntries.map(([k, v]: [string, any]) => (
                  <div key={k} className="glass-card px-3 py-2 flex justify-between items-center">
                    <span className="text-reverie-text-secondary">{k}</span>
                    <span className="font-mono text-amber-300">{typeof v === 'number' ? v.toFixed(2) : v}</span>
                  </div>
                ))}
              </div>
            ) : (
              <div className="text-reverie-text-muted text-xs">{t('memoryDetail.noCustomScores')}</div>
            )}
          </div>
        </div>

        <div className="px-6 py-4 border-t border-[var(--glass-border)] text-right">
          <button onClick={onClose} className="btn-purple">{t('common.close')}</button>
        </div>
      </div>
    </div>
  )
}
