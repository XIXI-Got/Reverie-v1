import { useT } from '../contexts/LanguageContext'
import { type MemoryGroupSummary } from '../lib/api'
import { useMemoryGroupsQuery } from '../lib/queries'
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
  const {
    data: groups = [],
    isLoading: loading,
    isError,
    error: queryError,
  } = useMemoryGroupsQuery()
  const error = isError
    ? (queryError instanceof Error ? queryError.message : t('memories.loadGroupsFailed'))
    : ''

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
