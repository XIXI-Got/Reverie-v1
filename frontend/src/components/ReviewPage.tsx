import { useState, useEffect, useCallback } from 'react'
import { api, type BucketMeta } from '../lib/api'
import { formatDate } from '../lib/memoryUi'
import { useT } from '../contexts/LanguageContext'

type ReviewItem = {
  id: string
  name: string
  content_preview: string
  source: string
  domain: string[]
  created?: string
}

export function ReviewPage({ onSelect: _onSelect }: { onSelect: (item: Partial<BucketMeta> & { id: string }) => void }) {
  const { t } = useT()
  const [items, setItems] = useState<ReviewItem[]>([])
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(true)
  const [acting, setActing] = useState<string | null>(null)
  const [selected, setSelected] = useState<Set<string>>(new Set())

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const data = await api.ingestPending()
      const nextItems = data.items || []
      setItems(nextItems)
      setTotal(data.total || 0)
      setSelected(prev => {
        const ids = new Set(nextItems.map(i => i.id))
        const kept = new Set([...prev].filter(id => ids.has(id)))
        return kept.size === prev.size ? prev : kept
      })
    } catch {
      setItems([])
      setTotal(0)
      setSelected(new Set())
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { load() }, [load])

  const allSelected = items.length > 0 && selected.size === items.length
  const someSelected = selected.size > 0

  function toggleSelect(id: string) {
    setSelected(prev => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  function toggleSelectAll() {
    if (allSelected) {
      setSelected(new Set())
    } else {
      setSelected(new Set(items.map(i => i.id)))
    }
  }

  async function handleApprove(id: string) {
    setActing(id)
    try {
      await api.ingestApprove(id)
      await load()
    } finally {
      setActing(null)
    }
  }

  async function handleReject(id: string) {
    if (!confirm(t('review.rejectConfirm'))) return
    setActing(id)
    try {
      await api.ingestReject(id)
      await load()
    } finally {
      setActing(null)
    }
  }

  async function handleBatchApprove() {
    const ids = [...selected]
    if (!ids.length) return
    setActing('batch-approve')
    try {
      for (const id of ids) {
        await api.ingestApprove(id)
      }
      setSelected(new Set())
      await load()
    } finally {
      setActing(null)
    }
  }

  async function handleBatchReject() {
    const ids = [...selected]
    if (!ids.length) return
    if (!confirm(t('review.batchRejectConfirm', { n: ids.length }))) return
    setActing('batch-reject')
    try {
      for (const id of ids) {
        await api.ingestReject(id)
      }
      setSelected(new Set())
      await load()
    } finally {
      setActing(null)
    }
  }

  const batchBusy = acting === 'batch-approve' || acting === 'batch-reject'

  return (
    <div className="page review-page">
      <div className="review-header">
        <h2 className="page-title">{t('review.title')}</h2>
        <span className="review-count">{loading ? '…' : t('review.pendingCount', { n: total })}</span>
      </div>

      {!loading && items.length > 0 && (
        <div className="review-batch-bar">
          <label className="review-select-all">
            <input
              type="checkbox"
              checked={allSelected}
              onChange={toggleSelectAll}
              disabled={batchBusy}
            />
            {t('review.selectAll')}
          </label>
          <span className="review-batch-count">
            {someSelected ? t('review.selectedCount', { n: selected.size }) : t('review.batchHint')}
          </span>
          <button
            type="button"
            className="review-btn review-btn-approve"
            disabled={!someSelected || batchBusy}
            onClick={handleBatchApprove}
          >
            {acting === 'batch-approve' ? t('review.batchApproving') : t('review.batchApprove')}
          </button>
          <button
            type="button"
            className="review-btn review-btn-reject"
            disabled={!someSelected || batchBusy}
            onClick={handleBatchReject}
          >
            {acting === 'batch-reject' ? t('review.batchRejecting') : t('review.batchReject')}
          </button>
        </div>
      )}

      {loading ? (
        <div className="loading-text">{t('review.loading')}</div>
      ) : items.length === 0 ? (
        <div className="loading-text">{t('review.empty')}</div>
      ) : (
        <div className="review-list">
          {items.map(item => (
            <div key={item.id} className={`review-card${selected.has(item.id) ? ' selected' : ''}`}>
              <label className="review-card-check">
                <input
                  type="checkbox"
                  checked={selected.has(item.id)}
                  onChange={() => toggleSelect(item.id)}
                  disabled={batchBusy || acting === item.id}
                />
              </label>
              <div className="review-card-body">
                <div className="review-card-top">
                  <span className="review-name">{item.name}</span>
                  {item.domain?.length > 0 && (
                    <span className="review-domain">{item.domain.join(' · ')}</span>
                  )}
                </div>
                <div className="review-preview">{item.content_preview}</div>
                <div className="review-meta">
                  <span>{item.source || t('common.unknownSource')}</span>
                  {item.created && <span>{formatDate(item.created)}</span>}
                </div>
                <div className="review-actions">
                  <button
                    className="review-btn review-btn-approve"
                    disabled={acting === item.id || batchBusy}
                    onClick={() => handleApprove(item.id)}
                  >
                    {t('review.approve')}
                  </button>
                  <button
                    className="review-btn review-btn-reject"
                    disabled={acting === item.id || batchBusy}
                    onClick={() => handleReject(item.id)}
                  >
                    {t('review.reject')}
                  </button>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
