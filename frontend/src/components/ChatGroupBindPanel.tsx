import { useState } from 'react'

import { useT } from '../contexts/LanguageContext'
import { type MemoryGroupSummary } from '../lib/api'
import { setLastMemoryGroupId } from '../lib/memoryGroupPrefs'
import { MemoryGroupPicker } from './MemoryGroupPicker'

type Props = {
  value: string | null
  onConfirm: (groupId: string, label: string) => void
  onClose: () => void
}

export function ChatGroupBindPanel({ value, onConfirm, onClose }: Props) {
  const { t } = useT()
  const [pendingId, setPendingId] = useState<string | null>(value)
  const [pendingLabel, setPendingLabel] = useState('')

  function handlePick(id: string, g: MemoryGroupSummary) {
    setPendingId(id)
    setPendingLabel(g.label)
  }

  function handleConfirm() {
    if (!pendingId) return
    setLastMemoryGroupId(pendingId)
    onConfirm(pendingId, pendingLabel)
  }

  return (
    <>
      <div className="chat-drawer-title">{t('chat.bindMemoryGroup')}</div>
      <p className="seed-card-picker-hint">{t('chat.bindHint')}</p>
      <MemoryGroupPicker
        compact
        value={value}
        pendingValue={pendingId}
        onPick={handlePick}
        emptyHint={t('memories.noGroups')}
      />
      <div className="seed-card-picker-actions">
        <button
          type="button"
          className="seed-card-picker-create"
          disabled={!pendingId}
          onClick={handleConfirm}
        >
          {t('chat.confirmBind')}
        </button>
        <button type="button" className="detail-action-btn" onClick={onClose}>
          {t('common.close')}
        </button>
      </div>
    </>
  )
}
