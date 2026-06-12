import { useCallback, useEffect, useState } from 'react'
import { useT } from '../contexts/LanguageContext'
import { api, type MemoryGroupSummary } from '../lib/api'
import { setLastMemoryGroupId } from '../lib/memoryGroupPrefs'

type Props = {
  value?: string | null
  /** 待确认高亮（选组后点确认才生效） */
  pendingValue?: string | null
  onChange?: (groupId: string, group: MemoryGroupSummary) => void
  /** 仅选中，不立即 onChange */
  onPick?: (groupId: string, group: MemoryGroupSummary) => void
  isDisabled?: (group: MemoryGroupSummary) => boolean
  disabledHint?: string
  compact?: boolean
  emptyHint?: string
  /** 不在列表中展示的记忆组 id */
  excludeIds?: string[]
}

export function MemoryGroupPicker({
  value = null,
  pendingValue,
  onChange,
  onPick,
  isDisabled,
  disabledHint,
  compact,
  emptyHint,
  excludeIds,
}: Props) {
  const { t } = useT()
  const resolvedDisabledHint = disabledHint ?? t('memories.unavailable')
  const resolvedEmptyHint = emptyHint ?? t('memories.noGroups')
  const [groups, setGroups] = useState<MemoryGroupSummary[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const data = await api.listMemoryGroups()
      setGroups(data.groups || [])
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : t('memories.loadGroupsFailed'))
      setGroups([])
    } finally {
      setLoading(false)
    }
  }, [t])

  useEffect(() => {
    load()
  }, [load])

  function handleSelect(id: string) {
    const g = groups.find(x => x.id === id)
    if (!g || isDisabled?.(g)) return
    if (onPick) {
      onPick(id, g)
      return
    }
    setLastMemoryGroupId(id)
    onChange?.(id, g)
  }

  const highlightId = pendingValue ?? value

  if (loading) {
    return <div className="memory-group-picker-empty">{t('memories.loadingGroups')}</div>
  }

  if (error && !groups.length) {
    return <div className="memory-group-picker-empty">{error}</div>
  }

  if (!groups.length) {
    return <div className="memory-group-picker-empty">{resolvedEmptyHint}</div>
  }

  const exclude = new Set((excludeIds || []).map(id => id.trim()).filter(Boolean))
  const visibleGroups = groups.filter(g => !exclude.has(g.id))

  if (!visibleGroups.length) {
    return <div className="memory-group-picker-empty">{resolvedEmptyHint}</div>
  }

  return (
    <div className={`memory-group-picker${compact ? ' memory-group-picker-compact' : ''}`}>
      {!compact && <div className="memory-group-picker-label">{t('memories.selectGroup')}</div>}
      <div className="memory-group-picker-list">
        {visibleGroups.map(g => {
          const disabled = isDisabled?.(g) ?? false
          return (
            <button
              key={g.id}
              type="button"
              className={`memory-group-item${highlightId === g.id ? ' selected' : ''}${disabled ? ' disabled' : ''}`}
              disabled={disabled}
              onClick={() => handleSelect(g.id)}
            >
              <span className="memory-group-item-title">{g.label}</span>
              <span className="memory-group-item-meta">
                {t('memories.chainCount', { n: g.chain_count ?? 0 })}
                {disabled ? ` · ${resolvedDisabledHint}` : ''}
                {!disabled && g.source_ref ? ` · ${g.source_ref}` : ''}
              </span>
            </button>
          )
        })}
      </div>
    </div>
  )
}
