import { useCallback, useEffect, useState } from 'react'

import { useT } from '../contexts/LanguageContext'
import { api, type MemoryGroupSummary, type MemorySegmentSummary } from '../lib/api'
import { setLastMemoryGroupId } from '../lib/memoryGroupPrefs'
import { MemoryGroupPicker } from './MemoryGroupPicker'

type Props = {
  compact?: boolean
  onCancel?: () => void
  onCreated: (conversationId: string) => void
  /** 继承当前对话或浏览页已选组 */
  initialGroupId?: string | null
}

export function SeedSegmentPicker({
  compact,
  onCancel,
  onCreated,
  initialGroupId,
}: Props) {
  const { t } = useT()
  const [step, setStep] = useState<'group' | 'segments'>(initialGroupId ? 'segments' : 'group')
  const [groupId, setGroupId] = useState<string | null>(initialGroupId ?? null)
  const [groupLabel, setGroupLabel] = useState('')
  const [segments, setSegments] = useState<MemorySegmentSummary[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [creating, setCreating] = useState(false)
  const [query, setQuery] = useState('')

  const loadSegments = useCallback(async (gid: string) => {
    setLoading(true)
    setError('')
    try {
      const data = await api.listMemorySegments(gid)
      setSegments(data.segments || [])
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : t('chat.loadSegmentsFailed'))
      setSegments([])
    } finally {
      setLoading(false)
    }
  }, [t])

  useEffect(() => {
    if (groupId && step === 'segments') loadSegments(groupId)
  }, [groupId, step, loadSegments])

  function handleGroupPick(id: string, group: MemoryGroupSummary) {
    setGroupId(id)
    setGroupLabel(group.label)
    setLastMemoryGroupId(id)
    setStep('segments')
    setSelected(new Set())
  }

  function toggle(id: string) {
    setSelected(prev => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  const filtered = segments.filter(seg => {
    const q = query.trim().toLowerCase()
    if (!q) return true
    const blob = [
      seg.title,
      seg.summary,
      ...(seg.card_titles || []),
      ...(seg.topic_labels || []),
    ]
      .filter(Boolean)
      .join(' ')
      .toLowerCase()
    return blob.includes(q)
  })

  async function handleCreate() {
    const ids = [...selected]
    if (!ids.length || creating) return
    setCreating(true)
    setError('')
    try {
      const conv = await api.createSeededConversationFromSegments(ids)
      onCreated(conv.id)
      setSelected(new Set())
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : t('chat.createSeedFailed'))
    } finally {
      setCreating(false)
    }
  }

  if (step === 'group') {
    return (
      <div className={`seed-card-picker${compact ? ' seed-card-picker-compact' : ''}`}>
        <div className="seed-card-picker-head">
          <div className="seed-card-picker-title">{t('chat.startFromSegments')}</div>
          {onCancel && (
            <button type="button" className="seed-card-picker-cancel" onClick={onCancel}>
              {t('common.backShort')}
            </button>
          )}
        </div>
        <p className="seed-card-picker-hint">{t('chat.segmentPickHint')}</p>
        <MemoryGroupPicker compact value={groupId} onChange={handleGroupPick} />
      </div>
    )
  }

  return (
    <div className={`seed-card-picker${compact ? ' seed-card-picker-compact' : ''}`}>
      <div className="seed-card-picker-head">
        <div className="seed-card-picker-title">{t('chat.startFromSegments')}</div>
        <button type="button" className="seed-card-picker-cancel" onClick={() => setStep('group')}>
          {t('chat.changeGroup')}
        </button>
      </div>
      <p className="seed-card-picker-hint">
        {t('chat.segmentGroupHint', { label: groupLabel || groupId || '' })}
      </p>
      <input
        className="chat-drawer-search seed-card-picker-search"
        placeholder={t('chat.filterSegments')}
        value={query}
        onChange={e => setQuery(e.target.value)}
      />
      <div className="seed-card-picker-list">
        {loading && <div className="chat-drawer-empty">{t('chat.loadingSegments')}</div>}
        {!loading && error && !segments.length && (
          <div className="chat-drawer-empty">{error}</div>
        )}
        {!loading && !error && filtered.length === 0 && (
          <div className="chat-drawer-empty">{t('chat.noMatchingSegments')}</div>
        )}
        {filtered.map(seg => {
          const checked = selected.has(seg.id)
          return (
            <label key={seg.id} className={`seed-card-item${checked ? ' selected' : ''}`}>
              <input
                type="checkbox"
                checked={checked}
                onChange={() => toggle(seg.id)}
              />
              <span className="seed-card-item-body">
                <span className="seed-card-item-title">{seg.title || seg.id}</span>
                {seg.summary && (
                  <span className="seed-card-item-summary">{seg.summary}</span>
                )}
                <span className="seed-card-item-meta">
                  {[
                    seg.card_count ? t('chat.sectionUnit', { n: seg.card_count }) : null,
                    ...(seg.topic_labels || []).slice(0, 3),
                  ]
                    .filter(Boolean)
                    .join(' · ')}
                </span>
              </span>
            </label>
          )
        })}
      </div>
      {error && segments.length > 0 && <div className="chat-error seed-card-picker-error">{error}</div>}
      <div className="seed-card-picker-actions">
        <span className="seed-card-picker-count">{t('chat.selectedSegments', { n: selected.size })}</span>
        <button
          type="button"
          className="seed-card-picker-create"
          disabled={!selected.size || creating}
          onClick={handleCreate}
        >
          {creating ? t('memoryCard.creating') : t('chat.createSeedConversation')}
        </button>
      </div>
    </div>
  )
}
