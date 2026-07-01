import { useCallback, useEffect, useMemo, useState } from 'react'

import { useT } from '../contexts/LanguageContext'
import { api, DEFAULT_LIVE_GROUP_ID, type MemoryGroupSummary } from '../lib/api'
import { MemoryGroupPicker } from './MemoryGroupPicker'

type ImportTarget = 'new' | 'existing'

type Props = {
  onClose: () => void
  onImported: (groupId: string, label: string) => void
}

function groupIsFull(g: MemoryGroupSummary): boolean {
  return (g.chain_count ?? 0) > 0
}

export function ChatMemoryImportPanel({ onClose, onImported }: Props) {
  const { t } = useT()
  const [target, setTarget] = useState<ImportTarget>('new')
  const [pendingGroupId, setPendingGroupId] = useState<string | null>(null)
  const [pendingGroup, setPendingGroup] = useState<MemoryGroupSummary | null>(null)
  const [groupLabel, setGroupLabel] = useState('')
  const [title, setTitle] = useState('')
  const [sourceRef, setSourceRef] = useState('')
  const [text, setText] = useState('')
  const [applySlice, setApplySlice] = useState(true)
  const [importing, setImporting] = useState(false)
  const [error, setError] = useState('')

  const selectedGroupFull = pendingGroup ? groupIsFull(pendingGroup) : false

  const canSubmit = useMemo(() => {
    if (!text.trim()) return false
    if (target === 'existing') return Boolean(pendingGroupId)
    return true
  }, [text, target, pendingGroupId])

  const resetExistingPick = useCallback(() => {
    setPendingGroupId(null)
    setPendingGroup(null)
  }, [])

  useEffect(() => {
    if (target === 'new') resetExistingPick()
  }, [target, resetExistingPick])

  async function handleConfirmImport() {
    if (!canSubmit || importing) return
    setImporting(true)
    setError('')
    try {
      if (target === 'existing' && pendingGroupId && selectedGroupFull) {
        await api.clearGroupImportedChain(pendingGroupId)
      }
      const res = await api.importConversation({
        text: text.trim(),
        ...(title.trim() ? { title: title.trim() } : {}),
        ...(target === 'existing' && pendingGroupId
          ? { memory_group_id: pendingGroupId }
          : groupLabel.trim()
            ? { memory_group_label: groupLabel.trim() }
            : {}),
        ...(sourceRef.trim() ? { source_ref: sourceRef.trim() } : {}),
        apply_slice: applySlice,
      })
      const gid = res.memory_group_id
      const label = res.memory_group?.label || pendingGroup?.label || groupLabel || gid
      if (!gid) throw new Error(t('chat.noGroupReturned'))
      onImported(gid, label)
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : t('import.importFailed'))
    } finally {
      setImporting(false)
    }
  }

  function handleFilePick(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file) return
    if (!sourceRef.trim()) setSourceRef(file.name)
    const reader = new FileReader()
    reader.onload = () => {
      const body = String(reader.result || '').trim()
      if (body) setText(body)
    }
    reader.readAsText(file, 'utf-8')
  }

  return (
    <div className="chat-memory-import">
      <div className="chat-drawer-title">{t('chat.importToGroup')}</div>
      <p className="seed-card-picker-hint">{t('chat.importToGroupHint')}</p>

      <div className="chat-import-target-row">
        <button
          type="button"
          className={`filter-btn${target === 'new' ? ' active' : ''}`}
          onClick={() => setTarget('new')}
        >
          {t('chat.newGroup')}
        </button>
        <button
          type="button"
          className={`filter-btn${target === 'existing' ? ' active' : ''}`}
          onClick={() => setTarget('existing')}
        >
          {t('chat.existingGroup')}
        </button>
      </div>

      {target === 'new' ? (
        <label className="import-field">
          <span>{t('import.groupName')}</span>
          <input
            className="import-input"
            placeholder={t('chat.defaultChainTitle')}
            value={groupLabel}
            onChange={e => setGroupLabel(e.target.value)}
          />
        </label>
      ) : (
        <>
          <div className="memory-group-picker-label">{t('chat.selectGroupClick')}</div>
          <MemoryGroupPicker
            compact
            pendingValue={pendingGroupId}
            onPick={(id, group) => {
              setPendingGroupId(id)
              setPendingGroup(group)
            }}
            excludeIds={[DEFAULT_LIVE_GROUP_ID]}
            emptyHint={t('chat.noImportableGroups')}
          />
          {pendingGroupId && selectedGroupFull && (
            <p className="chat-import-overwrite-hint">{t('chat.overwriteHint')}</p>
          )}
          {pendingGroupId && !selectedGroupFull && (
            <p className="chat-import-pending-hint">{t('chat.emptyGroupSelected')}</p>
          )}
          {pendingGroupId && selectedGroupFull && (
            <p className="chat-import-pending-hint">{t('chat.groupOverwriteHint')}</p>
          )}
        </>
      )}

      <label className="import-field">
        <span>{t('import.conversationText')}</span>
        <textarea
          className="import-textarea"
          rows={10}
          placeholder={t('chat.pasteFullConversation')}
          value={text}
          onChange={e => setText(e.target.value)}
        />
      </label>

      <div className="chat-import-file-row">
        <label className="detail-action-btn chat-import-file-btn">
          {t('chat.selectTxtFile')}
          <input type="file" accept=".txt,text/plain" className="chat-file-input" onChange={handleFilePick} />
        </label>
      </div>

      <div className="import-field-row">
        <label className="import-field">
          <span>{t('import.chainTitle')}</span>
          <input className="import-input" value={title} onChange={e => setTitle(e.target.value)} />
        </label>
        <label className="import-field">
          <span>{t('import.sourceFilename')}</span>
          <input className="import-input" value={sourceRef} onChange={e => setSourceRef(e.target.value)} />
        </label>
      </div>

      <label className="import-checkbox">
        <input type="checkbox" checked={applySlice} onChange={e => setApplySlice(e.target.checked)} />
        {t('chat.autoSliceShort')}
      </label>

      {error && <div className="chat-error">{error}</div>}

      <div className="seed-card-picker-actions">
        <button
          type="button"
          className="seed-card-picker-create"
          disabled={!canSubmit || importing}
          onClick={handleConfirmImport}
        >
          {importing
            ? selectedGroupFull && target === 'existing'
              ? t('chat.deleteAndImporting')
              : t('import.importing')
            : selectedGroupFull && target === 'existing'
              ? t('chat.deleteAndImport')
              : t('chat.confirmImport')}
        </button>
        <button type="button" className="detail-action-btn" onClick={onClose}>
          {t('common.close')}
        </button>
      </div>
    </div>
  )
}
