import { formatImportance, type MemoryListItem } from '../lib/api'
import { timeAgo } from '../lib/memoryUi'
import { useT } from '../contexts/LanguageContext'

export function MemoryCardSkeleton() {
  return (
    <div className="memory-card memory-card-skeleton" aria-hidden>
      <div className="card-top">
        <div className="skeleton skeleton-pill" />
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
  memory,
  onSelect,
}: {
  memory: MemoryListItem
  onSelect: (b: MemoryListItem) => void
}) {
  const { t } = useT()
  const tags = memory.topic_labels.slice(0, 4)
  const importance = typeof memory.importance === 'number' ? memory.importance : 0.5
  const impScore = formatImportance(importance)
  const title = memory.title || memory.content_preview?.slice(0, 40) || '…'
  const preview = memory.content_preview || memory.content || ''

  return (
    <div className="memory-card" onClick={() => onSelect(memory)}>
      <div className="card-top">
        {memory.category && (
          <span className="tag-pill tag-pill-category">{memory.category}</span>
        )}
        <span className="card-time">{timeAgo(memory.created_at, t('memories.justNow'))}</span>
      </div>

      <div className="card-title">{title}</div>
      {preview && preview !== title && (
        <div className="card-content">{preview}</div>
      )}

      {(memory.ref || tags.length > 0) && (
        <div className="card-tags">
          {memory.ref && (
            <span className="tag-pill tag-pill-ref">ref:{memory.ref}</span>
          )}
          {tags.map(tag => (
            <span key={tag} className="tag-pill">{tag}</span>
          ))}
        </div>
      )}

      <div className="card-footer">
        <span className="importance-label">{t('common.importance', { n: impScore })}</span>
        <button className="detail-btn" onClick={e => { e.stopPropagation(); onSelect(memory) }}>
          {t('common.viewDetails')}
        </button>
      </div>
    </div>
  )
}
