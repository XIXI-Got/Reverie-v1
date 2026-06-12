import { formatImportance, type BucketMeta } from '../lib/api'
import { timeAgo, vaDotClass } from '../lib/memoryUi'
import { useT } from '../contexts/LanguageContext'

export function MemoryCardSkeleton() {
  return (
    <div className="memory-card memory-card-skeleton" aria-hidden>
      <div className="card-top">
        <div className="skeleton skeleton-dot" />
        <div className="skeleton skeleton-va" />
        <div className="skeleton skeleton-time" />
      </div>
      <div className="skeleton skeleton-title" />
      <div className="skeleton skeleton-preview" />
      <div className="card-tags">
        <div className="skeleton skeleton-tag" />
        <div className="skeleton skeleton-tag skeleton-tag-sm" />
      </div>
      <div className="card-footer">
        <div className="skeleton skeleton-importance" />
        <div className="skeleton skeleton-detail-btn" />
      </div>
    </div>
  )
}

export function MemoryCard({
  bucket,
  onSelect,
}: {
  bucket: BucketMeta
  onSelect: (b: BucketMeta) => void
}) {
  const { t } = useT()
  const tags       = bucket.tags.slice(0, 4)
  const importance = typeof bucket.importance === 'number' ? bucket.importance : 0.5
  const impScore   = formatImportance(importance)
  const dotCls     = vaDotClass(bucket.valence)
  const title      = bucket.name || bucket.content_preview?.slice(0, 40) || '…'
  const preview    = bucket.content_preview || bucket.content || ''

  return (
    <div className="memory-card" onClick={() => onSelect(bucket)}>
      <div className="card-top">
        <div className={dotCls} />
        <span className="va-text">
          v{bucket.valence?.toFixed(1) ?? '0.5'}{'  '}a{bucket.arousal?.toFixed(1) ?? '0.3'}
        </span>
        <span className="card-time">{timeAgo(bucket.created_at, t('memories.justNow'))}</span>
      </div>

      <div className="card-title">{title}</div>
      {preview && preview !== title && (
        <div className="card-content">{preview}</div>
      )}

      {(bucket.ref || tags.length > 0) && (
        <div className="card-tags">
          {bucket.ref && (
            <span className="tag-pill tag-pill-ref">ref:{bucket.ref}</span>
          )}
          {tags.map(tag => (
            <span key={tag} className="tag-pill">{tag}</span>
          ))}
        </div>
      )}

      <div className="card-footer">
        <span className="importance-label">{t('common.importance', { n: impScore })}</span>
        <button className="detail-btn" onClick={e => { e.stopPropagation(); onSelect(bucket) }}>
          {t('common.viewDetails')}
        </button>
      </div>
    </div>
  )
}
