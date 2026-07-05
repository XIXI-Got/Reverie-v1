import { useEffect, useState, useRef } from 'react'
import { useT } from '../contexts/LanguageContext'
import { api, type ImportConversationResult } from '../lib/api'
import { useMemoryChainsQuery } from '../lib/queries'

type Props = {
  onClose: () => void
  batchGroupId?: string | null
  onImported?: (result: ImportConversationResult) => void
  onViewGroup?: (groupId: string) => void
  onRefresh?: () => void
}

function sliceStatusLabel(status: string | undefined, t: (key: string) => string): string {
  switch (status) {
    case 'pending': return t('import.statusPending')
    case 'running': return t('import.statusRunning')
    case 'done': return t('import.statusDone')
    case 'failed': return t('import.statusFailed')
    case 'skipped': return t('import.statusSkipped')
    default: return status || '—'
  }
}

export function ImportMemoryPanel({
  onClose,
  batchGroupId,
  onImported,
  onViewGroup,
  onRefresh,
}: Props) {
  const { t } = useT()
  const [text, setText] = useState('')
  const [title, setTitle] = useState('')
  const [groupLabel, setGroupLabel] = useState('')
  const [collection, setCollection] = useState('')
  const [sourceRef, setSourceRef] = useState('')
  const [applySlice, setApplySlice] = useState(true)
  const [importing, setImporting] = useState(false)
  const [slicing, setSlicing] = useState(false)
  const [error, setError] = useState('')
  const [result, setResult] = useState<ImportConversationResult | null>(null)
  const [toneAnchorEdit, setToneAnchorEdit] = useState('')
  const [savingStyle, setSavingStyle] = useState(false)
  const [styleSaveMsg, setStyleSaveMsg] = useState('')
  const [batchDir, setBatchDir] = useState('')
  const [batchFiles, setBatchFiles] = useState<File[]>([])
  const [batchImporting, setBatchImporting] = useState(false)
  const [batchApplySlice, setBatchApplySlice] = useState(true)
  const [batchCollection, setBatchCollection] = useState('')
  const [batchMsg, setBatchMsg] = useState('')
  const batchInputRef = useRef<HTMLInputElement>(null)
  const [pollChainId, setPollChainId] = useState<string | null>(null)
  const [pollGroupId, setPollGroupId] = useState<string | null>(null)

  const chainsQuery = useMemoryChainsQuery(pollGroupId, pollChainId, slicing)

  useEffect(() => {
    if (!slicing || !pollChainId || !pollGroupId || !chainsQuery.data) return
    const chain = (chainsQuery.data.chains || []).find(c => c.id === pollChainId)
    const status = chain?.slice_status
    if (status === 'done') {
      setResult(prev => ({
        ...(prev || {
          chain_id: pollChainId,
          memory_group_id: pollGroupId,
        }),
        chain_id: pollChainId,
        memory_group_id: pollGroupId,
        turn_count: chain?.turn_count,
        storage_mode: chain?.storage_mode,
        slice_status: 'done',
        card_count: chain?.card_count,
      }))
      setSlicing(false)
      setPollChainId(null)
      setPollGroupId(null)
    } else if (status === 'failed') {
      setResult(prev => prev ? {
        ...prev,
        slice_error: chain?.slice_error || t('import.sliceFailed'),
      } : prev)
      setSlicing(false)
      setPollChainId(null)
      setPollGroupId(null)
    }
  }, [chainsQuery.data, pollChainId, pollGroupId, slicing, t])

  async function handleSubmit() {
    const body = text.trim()
    if (!body || importing) return
    setImporting(true)
    setError('')
    setPollChainId(null)
    setPollGroupId(null)
    try {
      const res = await api.importConversation({
        text: body,
        ...(title.trim() ? { title: title.trim() } : {}),
        ...(groupLabel.trim() ? { memory_group_label: groupLabel.trim() } : {}),
        ...(batchGroupId ? { memory_group_id: batchGroupId } : {}),
        ...(sourceRef.trim() ? { source_ref: sourceRef.trim() } : {}),
        ...(collection.trim() ? { collection: collection.trim() } : {}),
        apply_slice: applySlice,
      })
      setResult(res)
      const sp = res.style_profile ?? res.memory_group?.style_profile
      setToneAnchorEdit(sp?.tone_anchor ?? '')
      onImported?.(res)

      if (
        applySlice
        && res.needs_slice
        && res.slice_status
        && !['done', 'skipped', 'failed'].includes(res.slice_status)
      ) {
        setSlicing(true)
        setPollChainId(res.chain_id)
        setPollGroupId(res.memory_group_id)
      }
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : t('import.importFailed'))
    } finally {
      setImporting(false)
    }
  }

  async function handleBatchImport() {
    if ((batchFiles.length === 0 && !batchDir.trim()) || batchImporting) return
    setBatchImporting(true)
    setBatchMsg('')
    try {
      if (batchFiles.length > 0) {
        // Upload files directly
        const formData = new FormData()
        for (const f of batchFiles) {
          formData.append('files', f, f.webkitRelativePath || f.name)
        }
        formData.append('apply_slice', String(batchApplySlice))
        if (batchCollection.trim()) {
          formData.append('collection', batchCollection.trim())
        }
        const result = await api.batchUpload(formData)
        const c = result.conversations ?? {}
        let msg = `导入完成：成功 ${c.ok ?? 0} / 失败 ${c.failed ?? 0} / 跳过 ${c.skipped ?? 0}`
        if ((c.failed ?? 0) > 0) {
          const failedItems = (c.items ?? [])
            .filter(item => item.status === 'error')
            .slice(0, 5)
          if (failedItems.length > 0) {
            msg += '\n' + failedItems
              .map(item => `· ${item.title}${item.error ? `: ${item.error}` : ''}`)
              .join('\n')
          }
        }
        onRefresh?.()
        setBatchMsg(msg)
        onImported?.(null as any)  // trigger parent refresh
      } else {
        // Fallback: use directory path (for local API access)
        const result = await api.batchImport({
          dir_path: batchDir,
          apply_slice: batchApplySlice,
          ...(batchCollection.trim() ? { collection: batchCollection.trim() } : {}),
        })
        const total = result.conversations?.total ?? 0
        const ok = result.conversations?.ok ?? 0
        const fail = result.conversations?.failed ?? 0
        setBatchMsg(`完成：${ok}/${total} 成功${fail ? `，${fail} 失败` : ''}`)
      }
    } catch (e: unknown) {
      setBatchMsg(e instanceof Error ? e.message : t('common.loadFailed'))
    } finally {
      setBatchImporting(false)
    }
  }

  async function handleSaveStyle() {
    const gid = result?.memory_group_id
    const anchor = toneAnchorEdit.trim()
    if (!gid || !anchor || savingStyle) return
    setSavingStyle(true)
    setStyleSaveMsg('')
    try {
      const res = await api.updateGroupStyleProfile(gid, anchor)
      const sp = res.style_profile ?? res.memory_group?.style_profile
      setResult(prev => prev ? {
        ...prev,
        style_profile: sp ?? prev.style_profile,
        memory_group: prev.memory_group
          ? { ...prev.memory_group, style_profile: sp ?? prev.memory_group.style_profile }
          : prev.memory_group,
      } : prev)
      setStyleSaveMsg(t('common.saved'))
    } catch (e: unknown) {
      setStyleSaveMsg(e instanceof Error ? e.message : t('common.saveFailed'))
    } finally {
      setSavingStyle(false)
    }
  }

  if (result) {
    const gid = result.memory_group_id
    const cardCount = result.card_count ?? result.saved_card_ids?.length ?? 0
    const busy = slicing || ['pending', 'running'].includes(result.slice_status || '')
    const detectedStyle = result.style_profile ?? result.memory_group?.style_profile

    return (
      <div className="import-memory-panel">
        <div className="import-memory-head">
          <h2 className="import-memory-title">{busy ? t('import.titleSlicing') : t('import.titleDone')}</h2>
          <button type="button" className="import-memory-close" onClick={onClose}>✕</button>
        </div>
        <div className="import-result-grid">
          <div className="import-result-cell">
            <div className="import-result-lbl">{t('import.memoryGroup')}</div>
            <div className="import-result-val">{result.memory_group?.label || gid}</div>
          </div>
          <div className="import-result-cell">
            <div className="import-result-lbl">{t('import.memoryChain')}</div>
            <div className="import-result-val">{result.chain_id}</div>
          </div>
          <div className="import-result-cell">
            <div className="import-result-lbl">{t('import.rounds')}</div>
            <div className="import-result-val">{result.turn_count ?? '—'}</div>
          </div>
          <div className="import-result-cell">
            <div className="import-result-lbl">{t('import.sliceStatus')}</div>
            <div className="import-result-val">{sliceStatusLabel(result.slice_status, t)}</div>
          </div>
          {cardCount > 0 && (
            <div className="import-result-cell">
              <div className="import-result-lbl">{t('import.segmentsCards')}</div>
              <div className="import-result-val">{cardCount} {t('common.cardsUnit')}</div>
            </div>
          )}
        </div>
        {busy && (
          <p className="import-memory-hint">{t('import.sliceWaitHint')}</p>
        )}
        {result.slice_error && (
          <div className="chat-error">{result.slice_error}</div>
        )}
        <div className="import-style-section">
          <div className="import-result-lbl">{t('import.detectedStyle')}</div>
          {detectedStyle?.tone_anchor ? (
            <p className="import-style-detected">{detectedStyle.tone_anchor}</p>
          ) : (
            <p className="import-memory-hint">{t('import.noStyleDetected')}</p>
          )}
          <label className="import-field">
            <span>{t('import.toneAnchor')}</span>
            <textarea
              className="import-style-edit"
              rows={3}
              value={toneAnchorEdit}
              onChange={e => setToneAnchorEdit(e.target.value)}
              placeholder={t('import.tonePlaceholder')}
            />
          </label>
          <div className="import-style-actions">
            <button
              type="button"
              className="detail-action-btn"
              disabled={!toneAnchorEdit.trim() || savingStyle}
              onClick={() => { void handleSaveStyle() }}
            >
              {savingStyle ? t('import.savingStyle') : t('import.saveStyle')}
            </button>
            {styleSaveMsg && <span className="import-style-save-msg">{styleSaveMsg}</span>}
          </div>
        </div>
        <p className="import-memory-hint">{t('import.noAutoChat')}</p>
        <div className="detail-actions">
          {gid && onViewGroup && (
            <button type="button" className="detail-action-btn" onClick={() => onViewGroup(gid)}>
              {t('import.viewGroup')}
            </button>
          )}
          <button type="button" className="detail-action-btn" onClick={onClose}>{t('common.close')}</button>
        </div>
      </div>
    )
  }

  return (
    <div className="import-memory-panel">
      <div className="import-memory-head">
        <h2 className="import-memory-title">{t('import.title')}</h2>
        <button type="button" className="import-memory-close" onClick={onClose}>✕</button>
      </div>
      <p className="import-memory-hint">{t('import.description')}</p>
      <label className="import-field">
        <span>{t('import.conversationText')}</span>
        <textarea
          className="import-textarea"
          rows={12}
          placeholder={t('import.textPlaceholder')}
          value={text}
          onChange={e => setText(e.target.value)}
        />
      </label>
      <div className="import-field-row">
        <label className="import-field">
          <span>{t('import.chainTitle')}</span>
          <input className="import-input" value={title} onChange={e => setTitle(e.target.value)} />
        </label>
        <label className="import-field">
          <span>{t('import.groupName')}</span>
          <input
            className="import-input"
            placeholder={t('import.groupPlaceholder')}
            value={groupLabel}
            onChange={e => setGroupLabel(e.target.value)}
          />
        </label>
      </div>
      <label className="import-field">
        <span>{t('import.sourceFilename')}</span>
        <input className="import-input" value={sourceRef} onChange={e => setSourceRef(e.target.value)} />
      </label>
      <label className="import-field">
        <span>{t('import.collection')}</span>
        <input
          className="import-input"
          placeholder={t('import.collectionPlaceholder')}
          value={collection}
          onChange={e => setCollection(e.target.value)}
        />
      </label>
      <label className="import-checkbox">
        <input type="checkbox" checked={applySlice} onChange={e => setApplySlice(e.target.checked)} />
        {t('import.autoSlice')}
      </label>
      {/* ── Batch directory import ── */}
      <div className="import-batch-section">
        <hr className="import-batch-divider" />
        <h3 className="import-memory-hint" style={{ fontWeight: 600, marginBottom: '0.5rem' }}>{t('import.batchTitle')}</h3>
        <p className="import-memory-hint" style={{ fontSize: '0.85rem' }}>{t('import.batchHint')}</p>
        <div className="import-field-row" style={{ marginTop: '0.75rem' }}>
          <button
            type="button"
            className="detail-action-btn"
            style={{ flex: 1 }}
            onClick={() => batchInputRef.current?.click()}
          >
            {batchFiles.length > 0
              ? t('import.filesSelected', { n: batchFiles.length })
              : t('import.chooseFolder')}
          </button>
          <input
            ref={batchInputRef}
            type="file"
            // @ts-ignore webkitdirectory is widely supported
            webkitdirectory=""
            directory=""
            multiple
            style={{ display: 'none' }}
            onChange={e => {
              const files = Array.from(e.target.files || [])
              setBatchFiles(files)
              if (files.length > 0) {
                // infer folder name from first file's relative path
                const rel = files[0].webkitRelativePath || files[0].name
                const folder = rel.split('/')[0] || ''
                setBatchDir(folder)
              }
            }}
          />
          {batchFiles.length > 0 && (
            <button
              type="button"
              className="detail-action-btn"
              style={{ minWidth: 'auto', padding: '0 0.75rem' }}
              onClick={() => { setBatchFiles([]); setBatchDir('') }}
              title={t('common.clear')}
            >✕</button>
          )}
        </div>
        <label className="import-checkbox">
          <input type="checkbox" checked={batchApplySlice} onChange={e => setBatchApplySlice(e.target.checked)} />
          {t('import.autoSlice')}
        </label>
        <label className="import-field" style={{ marginTop: '0.5rem' }}>
          <span>{t('import.collection')}</span>
          <input
            className="import-input"
            placeholder={t('import.collectionPlaceholder')}
            value={batchCollection}
            onChange={e => setBatchCollection(e.target.value)}
          />
        </label>
        {batchMsg && <div className="chat-hint" style={{ marginTop: '0.5rem' }}>{batchMsg}</div>}
        <button
          type="button"
          className="detail-action-btn memory-card-start-chat"
          disabled={(batchFiles.length === 0 && !batchDir.trim()) || batchImporting}
          style={{ marginTop: '0.75rem' }}
          onClick={handleBatchImport}
        >
          {batchImporting ? t('import.batchImporting') : t('import.batchStart')}
        </button>
      </div>
      {error && <div className="chat-error">{error}</div>}
      <div className="detail-actions">
        <button
          type="button"
          className="detail-action-btn memory-card-start-chat"
          disabled={!text.trim() || importing}
          onClick={handleSubmit}
        >
          {importing ? t('import.importing') : t('import.startImport')}
        </button>
        <button type="button" className="detail-action-btn" onClick={onClose}>{t('common.cancel')}</button>
      </div>
    </div>
  )
}
