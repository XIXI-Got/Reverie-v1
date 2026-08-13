import { useState, useEffect, useCallback } from 'react'
import { api, type BucketMeta } from '../lib/api'
import { useT } from '../contexts/LanguageContext'

type ReviewItem = {
  id: string
  name: string
  content_preview: string
  source: string
  domain: string[]
  created?: string
}

/** Minimal ingest pending review (#38): approve / reject only. No web search. */
export function ReviewPage({ onSelect: _onSelect }: { onSelect: (item: Partial<BucketMeta> & { id: string }) => void }) {
  const { t } = useT()
  const [items, setItems] = useState<ReviewItem[]>([])
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(true)
  const [acting, setActing] = useState<string | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const data = await api.ingestPending()
      setItems(data.items || [])
      setTotal(data.total || 0)
    } catch {
      setItems([])
      setTotal(0)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { load() }, [load])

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

  return (
    <div className="page review-page review-page--minimal">
      <div className="review-header">
        <h2 className="page-title">{t('review.title')}</h2>
        <span className="review-count">{loading ? '…' : t('review.pendingCount', { n: total })}</span>
      </div>
      <p className="config-hint">{t('review.ingestOnlyHint')}</p>

      {loading ? (
        <div className="loading-text">{t('review.loading')}</div>
      ) : items.length === 0 ? (
        <div className="loading-text">{t('review.empty')}</div>
      ) : (
        <div className="review-list">
          {items.map(item => (
            <div key={item.id} className="review-card">
              <div className="review-card-body">
                <div className="review-card-top">
                  <span className="review-name">{item.name}</span>
                </div>
                <div className="review-preview">{item.content_preview}</div>
                <div className="review-actions">
                  <button
                    className="review-btn review-btn-approve"
                    disabled={acting === item.id}
                    onClick={() => handleApprove(item.id)}
                  >
                    {t('review.approve')}
                  </button>
                  <button
                    className="review-btn review-btn-reject"
                    disabled={acting === item.id}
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
