import { useEffect, useState, useRef } from 'react'
import { useT } from '../contexts/LanguageContext'
import { api, type ImportConversationResult, type StyleCalibration, type StyleProfile } from '../lib/api'
import { submitConversationImport } from '../lib/importConversation'
import { useConfigQuery, useMemoryChainsQuery } from '../lib/queries'
import { PersonaCalibrationLab } from './PersonaCalibrationLab'

type Props = {
  onClose?: () => void
  embedded?: boolean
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
  embedded = false,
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
  const [conversationDate, setConversationDate] = useState('')
  const [dateRangeStart, setDateRangeStart] = useState('')
  const [dateRangeEnd, setDateRangeEnd] = useState('')
  const [applySlice, setApplySlice] = useState(true)
  const [importing, setImporting] = useState(false)
  const [slicing, setSlicing] = useState(false)
  const [error, setError] = useState('')
  const [result, setResult] = useState<ImportConversationResult | null>(null)
  const [toneAnchorEdit, setToneAnchorEdit] = useState('')
  const [savingStyle, setSavingStyle] = useState(false)
  const [styleSaveMsg, setStyleSaveMsg] = useState('')
  const [calibrating, setCalibrating] = useState(false)
  const [applyingCal, setApplyingCal] = useState(false)
  const [calibMsg, setCalibMsg] = useState('')
  const [calibration, setCalibration] = useState<StyleCalibration | null>(null)
  const [batchDir, setBatchDir] = useState('')
  const [batchFiles, setBatchFiles] = useState<File[]>([])
  const [batchImporting, setBatchImporting] = useState(false)
  const [batchApplySlice, setBatchApplySlice] = useState(true)
  const [batchCollection, setBatchCollection] = useState('')
  const [batchMsg, setBatchMsg] = useState('')
  const batchInputRef = useRef<HTMLInputElement>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)
  const [advancedOpen, setAdvancedOpen] = useState(false)
  const [runPersonaCalibration, setRunPersonaCalibration] = useState(false)
  const [personaLabGroupId, setPersonaLabGroupId] = useState<string | null>(null)
  const [pollChainId, setPollChainId] = useState<string | null>(null)
  const [pollGroupId, setPollGroupId] = useState<string | null>(null)

  const { data: runtimeConfig } = useConfigQuery()
  const personaEnabled = runtimeConfig?.features?.persona !== false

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
    const hasGroup = Boolean(batchGroupId || groupLabel.trim())
    if (!body || !hasGroup || importing) return
    setImporting(true)
    setError('')
    setPollChainId(null)
    setPollGroupId(null)
    try {
      const res = await submitConversationImport({
        text: body,
        title: title.trim(),
        groupLabel: groupLabel.trim(),
        memoryGroupId: batchGroupId ?? undefined,
        sourceRef: sourceRef.trim(),
        collection: collection.trim(),
        conversationDate: conversationDate.trim(),
        dateRangeStart: dateRangeStart.trim(),
        dateRangeEnd: dateRangeEnd.trim(),
        applySlice,
      })
      setResult(res)
      const sp = res.style_profile ?? res.memory_group?.style_profile
      setToneAnchorEdit(sp?.tone_anchor ?? '')
      setCalibration(sp?.calibration ?? null)
      setCalibMsg('')
      if (runPersonaCalibration && res.memory_group_id) {
        setPersonaLabGroupId(res.memory_group_id)
      } else {
        setPersonaLabGroupId(null)
      }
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
      if (sp?.calibration) setCalibration(sp.calibration)
      setStyleSaveMsg(t('common.saved'))
    } catch (e: unknown) {
      setStyleSaveMsg(e instanceof Error ? e.message : t('common.saveFailed'))
    } finally {
      setSavingStyle(false)
    }
  }

  function patchStyleResult(sp: StyleProfile | null | undefined) {
    if (!sp) return
    setResult(prev => prev ? {
      ...prev,
      style_profile: sp,
      memory_group: prev.memory_group
        ? { ...prev.memory_group, style_profile: sp }
        : prev.memory_group,
    } : prev)
    setToneAnchorEdit(sp.tone_anchor ?? '')
    setCalibration(sp.calibration ?? null)
  }

  async function handleCalibrate() {
    const gid = result?.memory_group_id
    if (!gid || calibrating) return
    setCalibrating(true)
    setCalibMsg('')
    try {
      const res = await api.calibrateGroupStyle(gid, text.trim() || undefined)
      const sp = res.style_profile ?? res.memory_group?.style_profile
      patchStyleResult(sp ?? undefined)
      setCalibration(res.calibration ?? sp?.calibration ?? null)
      setCalibMsg(t('import.calibratePending'))
    } catch (e: unknown) {
      setCalibMsg(e instanceof Error ? e.message : t('import.calibrateFailed'))
    } finally {
      setCalibrating(false)
    }
  }

  async function handleApplyCal(action: 'apply' | 'reject') {
    const gid = result?.memory_group_id
    if (!gid || applyingCal) return
    setApplyingCal(true)
    setCalibMsg('')
    try {
      const res = await api.applyGroupStyle(gid, action)
      const sp = res.style_profile ?? res.memory_group?.style_profile
      patchStyleResult(sp ?? undefined)
      setCalibMsg(action === 'apply' ? t('common.saved') : t('import.calibrateReject'))
    } catch (e: unknown) {
      setCalibMsg(e instanceof Error ? e.message : t('common.saveFailed'))
    } finally {
      setApplyingCal(false)
    }
  }

  if (result) {
    const gid = result.memory_group_id
    const cardCount = result.card_count ?? result.saved_card_ids?.length ?? 0
    const busy = slicing || ['pending', 'running'].includes(result.slice_status || '')
    const detectedStyle = result.style_profile ?? result.memory_group?.style_profile

    return (
      <div className={`import-memory-panel${embedded ? ' import-memory-panel--embedded' : ''}`}>
        <div className="import-memory-head">
          <h2 className="import-memory-title">{busy ? t('import.titleSlicing') : t('import.titleDone')}</h2>
          {onClose && (
            <button type="button" className="import-memory-close" onClick={onClose}>✕</button>
          )}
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
            <button
              type="button"
              className="detail-action-btn"
              disabled={!gid || calibrating}
              onClick={() => { void handleCalibrate() }}
              title={t('import.calibrateHint')}
            >
              {calibrating ? t('import.calibrating') : t('import.calibrate')}
            </button>
            {styleSaveMsg && <span className="import-style-save-msg">{styleSaveMsg}</span>}
            {calibMsg && <span className="import-style-save-msg">{calibMsg}</span>}
          </div>
          {calibration?.status === 'pending_confirm' && (
            <div className="import-calib-report">
              <div className="import-result-lbl">
                {t('import.calibratePending')}
                {typeof calibration.score === 'number' && (
                  <span> · {t('import.calibrateScore')} {Math.round(calibration.score)}</span>
                )}
              </div>
              {(calibration.below_min_score
                || (typeof calibration.score === 'number'
                  && typeof calibration.min_score_to_apply === 'number'
                  && calibration.score < calibration.min_score_to_apply)) && (
                <p className="import-memory-hint import-calib-warn">{t('import.calibrateBelowMin')}</p>
              )}
              {typeof calibration.skipped_holdout === 'number' && calibration.skipped_holdout > 0 && (
                <p className="import-memory-hint">
                  {t('import.calibrateSkippedHoldout')}: {calibration.skipped_holdout}
                </p>
              )}
              {calibration.pending_tone_anchor && (
                <p className="import-style-detected">{calibration.pending_tone_anchor}</p>
              )}
              {calibration.dimensions && Object.keys(calibration.dimensions).length > 0 && (
                <div className="import-calib-dims">
                  <span className="import-result-lbl">{t('import.calibrateDims')}</span>
                  <ul>
                    {Object.entries(calibration.dimensions).slice(0, 8).map(([k, v]) => (
                      <li key={k}>{k}: {Math.round(Number(v))}</li>
                    ))}
                  </ul>
                </div>
              )}
              {(calibration.samples || []).slice(0, 2).map((s, i) => (
                <div key={i} className="import-calib-sample">
                  {s.user && <p className="import-memory-hint">Q: {s.user}</p>}
                  <div className="import-calib-pair">
                    <div>
                      <div className="import-result-lbl">{t('import.calibrateRef')}</div>
                      <p>{s.reference}</p>
                    </div>
                    <div>
                      <div className="import-result-lbl">{t('import.calibrateTrial')}</div>
                      <p>{s.trial}</p>
                    </div>
                  </div>
                </div>
              ))}
              <div className="import-style-actions">
                <button
                  type="button"
                  className="detail-action-btn memory-card-start-chat"
                  disabled={applyingCal}
                  onClick={() => { void handleApplyCal('apply') }}
                >
                  {t('import.calibrateApply')}
                </button>
                <button
                  type="button"
                  className="detail-action-btn"
                  disabled={applyingCal}
                  onClick={() => { void handleApplyCal('reject') }}
                >
                  {t('import.calibrateReject')}
                </button>
                <button
                  type="button"
                  className="detail-action-btn"
                  disabled={calibrating}
                  onClick={() => { void handleCalibrate() }}
                >
                  {t('import.calibrateRerun')}
                </button>
              </div>
            </div>
          )}
        </div>
        <p className="import-memory-hint">{t('import.noAutoChat')}</p>
        {personaEnabled && personaLabGroupId && (
          <div className="import-persona-lab" style={{ marginTop: '1rem' }}>
            <div className="import-result-lbl">{t('import.personaCalibrationLab')}</div>
            <PersonaCalibrationLab lockedGroupId={personaLabGroupId} />
          </div>
        )}
        <div className="detail-actions">
          {gid && onViewGroup && (
            <button type="button" className="detail-action-btn" onClick={() => onViewGroup(gid)}>
              {t('import.viewGroup')}
            </button>
          )}
          {onClose && (
            <button type="button" className="detail-action-btn" onClick={onClose}>{t('common.close')}</button>
          )}
        </div>
      </div>
    )
  }

  return (
    <div className={`import-memory-panel${embedded ? ' import-memory-panel--embedded' : ''}`}>
      <div className="import-memory-head">
        <h2 className="import-memory-title">{t('import.title')}</h2>
        {onClose && (
          <button type="button" className="import-memory-close" onClick={onClose}>✕</button>
        )}
      </div>
      <p className="import-memory-hint">{t('import.description')}</p>

      <label className="import-field">
        <span>{t('import.groupNameRequired')}</span>
        <input
          className="import-input"
          placeholder={t('import.groupPlaceholder')}
          value={groupLabel}
          onChange={e => setGroupLabel(e.target.value)}
          required
        />
      </label>

      <label className="import-field">
        <span>{t('import.conversationText')}</span>
        <textarea
          className="import-textarea"
          rows={10}
          placeholder={t('import.textPlaceholder')}
          value={text}
          onChange={e => setText(e.target.value)}
        />
      </label>

      <div className="import-field-row">
        <button
          type="button"
          className="detail-action-btn"
          onClick={() => fileInputRef.current?.click()}
        >
          {t('import.chooseFile')}
        </button>
        <input
          ref={fileInputRef}
          type="file"
          accept=".txt,.md,.json,.csv,.log"
          style={{ display: 'none' }}
          onChange={e => {
            const file = e.target.files?.[0]
            e.target.value = ''
            if (!file) return
            const reader = new FileReader()
            reader.onload = () => {
              const content = String(reader.result || '')
              setText(content)
              if (!sourceRef.trim()) setSourceRef(file.name)
            }
            reader.readAsText(file)
          }}
        />
      </div>

      <button
        type="button"
        className="import-advanced-toggle"
        aria-expanded={advancedOpen}
        onClick={() => setAdvancedOpen(o => !o)}
      >
        <span className={`import-advanced-chevron${advancedOpen ? ' open' : ''}`} aria-hidden>▸</span>
        {t('import.advancedOptions')}
      </button>

      {advancedOpen && (
        <div className="import-advanced-panel">
          <label className="import-field">
            <span>{t('import.chainTitle')}</span>
            <input className="import-input" value={title} onChange={e => setTitle(e.target.value)} />
          </label>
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
          <div className="import-field-row">
            <label className="import-field">
              <span>{t('import.conversationDate')}</span>
              <input
                className="import-input"
                type="date"
                value={conversationDate}
                onChange={e => setConversationDate(e.target.value)}
              />
            </label>
            <label className="import-field">
              <span>{t('import.dateRangeStart')}</span>
              <input
                className="import-input"
                type="date"
                value={dateRangeStart}
                onChange={e => setDateRangeStart(e.target.value)}
              />
            </label>
            <label className="import-field">
              <span>{t('import.dateRangeEnd')}</span>
              <input
                className="import-input"
                type="date"
                value={dateRangeEnd}
                onChange={e => setDateRangeEnd(e.target.value)}
              />
            </label>
          </div>
          <p className="import-memory-hint" style={{ fontSize: '0.85rem' }}>
            {t('import.conversationDateHint')}
          </p>
          <label className="import-checkbox">
            <input type="checkbox" checked={applySlice} onChange={e => setApplySlice(e.target.checked)} />
            {t('import.autoSlice')}
          </label>
          {personaEnabled && (
            <>
              <label className="import-checkbox">
                <input
                  type="checkbox"
                  checked={runPersonaCalibration}
                  onChange={e => setRunPersonaCalibration(e.target.checked)}
                />
                {t('import.runPersonaCalibration')}
              </label>
              <p className="import-memory-hint" style={{ fontSize: '0.85rem' }}>
                {t('import.runPersonaCalibrationHint')}
              </p>
            </>
          )}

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
                // @ts-expect-error webkitdirectory
                webkitdirectory=""
                directory=""
                multiple
                style={{ display: 'none' }}
                onChange={e => {
                  const files = Array.from(e.target.files || [])
                  setBatchFiles(files)
                  if (files.length > 0) {
                    const rel = files[0].webkitRelativePath || files[0].name
                    const folder = rel.split('/')[0] || ''
                    setBatchDir(folder)
                  }
                }}
              />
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
        </div>
      )}

      {error && <div className="chat-error">{error}</div>}
      <div className="detail-actions">
        <button
          type="button"
          className="detail-action-btn memory-card-start-chat"
          disabled={!text.trim() || !(batchGroupId || groupLabel.trim()) || importing}
          onClick={handleSubmit}
        >
          {importing ? t('import.importing') : t('import.startImport')}
        </button>
        {onClose && (
          <button type="button" className="detail-action-btn" onClick={onClose}>{t('common.cancel')}</button>
        )}
      </div>
    </div>
  )
}
