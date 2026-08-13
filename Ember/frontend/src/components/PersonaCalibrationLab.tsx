import { useEffect, useMemo, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import {
  api,
  DEFAULT_LIVE_GROUP_ID,
  type CalibrationHistoryEntry,
  type PersonaAnchorInfo,
  type PersonaCatchphraseModule,
  type PersonaSamplePreview,
  type StyleCalibration,
  type StyleProfile,
} from '../lib/api'
import { queryKeys, useMemoryGroupsQuery } from '../lib/queries'
import { useT } from '../contexts/LanguageContext'

type ModeOverride = 'auto' | 'dialogue' | 'corpus'

const MODULE_LABEL_KEYS: Record<string, 'config.personaLabModuleCore' | 'config.personaLabModuleVoice' | 'config.personaLabModulePosture' | 'config.personaLabModuleBoundary' | 'config.personaLabModuleSurface' | 'config.personaLabModuleCatchphrase'> = {
  core: 'config.personaLabModuleCore',
  voice: 'config.personaLabModuleVoice',
  posture: 'config.personaLabModulePosture',
  boundary: 'config.personaLabModuleBoundary',
  surface: 'config.personaLabModuleSurface',
  catchphrase: 'config.personaLabModuleCatchphrase',
}

function formatCatchphraseModule(item: string | PersonaCatchphraseModule): string {
  if (typeof item === 'string') return item
  const trigger = String(item.trigger ?? '').trim()
  const pattern = String(item.response_pattern ?? '').trim()
  if (trigger && pattern) return `${trigger} → ${pattern}`
  return trigger || pattern
}

function moduleSuggestionEntries(calibration: StyleCalibration): Array<[string, string]> {
  const raw = calibration.module_suggestions
    ?? calibration.diagnostic?.suggestions
    ?? calibration.block_suggestions
    ?? {}
  return Object.entries(raw).filter(([, v]) => Boolean(v))
}

/** #28a persona calibration lab — #30–#33 multi-format sample preview + calibration. */
export function PersonaCalibrationLab({
  lockedGroupId,
}: {
  /** When set (memory group detail), hide group picker and bind to this group. */
  lockedGroupId?: string
} = {}) {
  const { t } = useT()
  const queryClient = useQueryClient()
  const { data: groups = [] } = useMemoryGroupsQuery()
  const eligible = groups.filter(g => g.id !== DEFAULT_LIVE_GROUP_ID)

  const [groupId, setGroupId] = useState(lockedGroupId || '')
  const [persona, setPersona] = useState<PersonaAnchorInfo | null>(null)
  const [sampleText, setSampleText] = useState('')
  const [modeOverride, setModeOverride] = useState<ModeOverride>('auto')
  const [personaSpeaker, setPersonaSpeaker] = useState('')
  const [preview, setPreview] = useState<PersonaSamplePreview | null>(null)
  const [previewLoading, setPreviewLoading] = useState(false)
  const [calibrating, setCalibrating] = useState(false)
  const [applying, setApplying] = useState(false)
  const [msg, setMsg] = useState('')
  const [calibration, setCalibration] = useState<StyleCalibration | null>(null)
  const [freshConfirm, setFreshConfirm] = useState(false)

  const selected = eligible.find(g => g.id === groupId) ?? null
  const selectedProfile = selected?.style_profile ?? null

  const needsSpeakerPick = useMemo(() => {
    if (!preview || preview.mode !== 'dialogue') return false
    const warnings = preview.warnings ?? []
    const unknown = warnings.some(w =>
      w.includes('persona_speaker') || w.includes('说话人'))
    const speakers = preview.speakers ?? []
    const hasAlias = speakers.some(s => ['我', '用户', '助手', 'user', 'assistant'].includes(s.name))
    return unknown || (speakers.length >= 2 && !hasAlias && !personaSpeaker)
  }, [preview, personaSpeaker])

  const calibrateBlocked = useMemo(() => {
    if (!sampleText.trim()) return false
    if (preview?.mode === 'corpus' && preview.corpus_sufficient === false) return true
    if (needsSpeakerPick && !personaSpeaker) return true
    return false
  }, [sampleText, preview, needsSpeakerPick, personaSpeaker])

  useEffect(() => {
    if (lockedGroupId) setGroupId(lockedGroupId)
  }, [lockedGroupId])

  useEffect(() => {
    setCalibration(selectedProfile?.calibration ?? null)
    setMsg('')
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [groupId])

  useEffect(() => {
    if (!groupId) {
      setPersona(null)
      return
    }
    let alive = true
    api.getMemoryGroupPersona(groupId)
      .then(res => { if (alive) setPersona(res.persona) })
      .catch(() => { if (alive) setPersona(null) })
    return () => { alive = false }
  }, [groupId, calibration?.status])

  useEffect(() => {
    const text = sampleText.trim()
    if (!text) {
      setPreview(null)
      setPreviewLoading(false)
      return
    }
    setPreviewLoading(true)
    const timer = window.setTimeout(() => {
      void api.previewPersonaSample(text, {
        mode: modeOverride,
        personaSpeaker: personaSpeaker || undefined,
      })
        .then(res => setPreview(res))
        .catch(() => setPreview(null))
        .finally(() => setPreviewLoading(false))
    }, 500)
    return () => window.clearTimeout(timer)
  }, [sampleText, modeOverride, personaSpeaker])

  function patchProfile(sp?: StyleProfile | null) {
    if (sp !== undefined) setCalibration(sp?.calibration ?? null)
    void queryClient.invalidateQueries({ queryKey: queryKeys.memoryGroups })
  }

  function previewStatusLine(): string {
    if (!sampleText.trim()) return ''
    if (previewLoading) return t('config.personaLabPreviewLoading')
    if (!preview) return t('config.personaLabPreviewEmpty')
    if (preview.mode === 'corpus') {
      if (preview.corpus_sufficient === false) {
        return t('config.personaLabPreviewCorpusInsufficient')
      }
      return t('config.personaLabPreviewCorpus', {
        count: preview.segment_count ?? preview.segments_estimate ?? 0,
      })
    }
    const count = preview.round_count ?? preview.rounds_estimate ?? 0
    const dialect = preview.dialect === 'colon'
      ? t('config.personaLabDialectColon')
      : t('config.personaLabDialectBracket')
    const names = (preview.speakers ?? []).map(s => s.name).join(' / ')
    if (names) {
      return t('config.personaLabPreviewDialogueNamed', { names, count, dialect })
    }
    return t('config.personaLabPreviewDialogue', { count, dialect })
  }

  async function runCalibration(runStrategy?: 'fresh' | 'continue') {
    if (!groupId || calibrating || calibrateBlocked) return
    if (runStrategy === 'fresh' && !freshConfirm) {
      setFreshConfirm(true)
      setMsg(t('config.personaLabFreshConfirm'))
      return
    }
    setCalibrating(true)
    setMsg('')
    setFreshConfirm(false)
    try {
      const res = await api.calibrateGroupStyle(groupId, sampleText.trim() || undefined, {
        mode: modeOverride,
        personaSpeaker: personaSpeaker || undefined,
        strategy: runStrategy,
      })
      const sp = res.style_profile ?? res.memory_group?.style_profile
      patchProfile(sp)
      setCalibration(res.calibration ?? sp?.calibration ?? null)
      setMsg(t('import.calibratePending'))
    } catch (e: unknown) {
      setMsg(e instanceof Error ? e.message : t('import.calibrateFailed'))
    } finally {
      setCalibrating(false)
    }
  }

  async function decide(action: 'apply' | 'reject') {
    if (!groupId || applying) return
    setApplying(true)
    setMsg('')
    try {
      const res = await api.applyGroupStyle(groupId, action)
      const sp = res.style_profile ?? res.memory_group?.style_profile
      patchProfile(sp)
      setMsg(action === 'apply' ? t('common.saved') : t('import.calibrateReject'))
    } catch (e: unknown) {
      setMsg(e instanceof Error ? e.message : t('common.saveFailed'))
    } finally {
      setApplying(false)
    }
  }

  const sourceLabel = persona?.source === 'calibration'
    ? t('chat.personaSourceCalibration')
    : persona?.source === 'group'
      ? t('chat.personaSourceGroup')
      : t('chat.personaSourceDefault')

  const pending = calibration?.status === 'pending_confirm'
  const belowMin = !!calibration && (
    calibration.below_min_score
    || (typeof calibration.score === 'number'
      && typeof calibration.min_score_to_apply === 'number'
      && calibration.score < calibration.min_score_to_apply)
  )
  const isCorpusResult = calibration?.sample_mode === 'corpus'
  const historyRows = calibration?.history ?? selectedProfile?.calibration_history ?? []

  return (
    <section className="config-section">
      <div className="config-section-title">{t('config.personaLabTitle')}</div>
      <div className="config-hint">{t('config.personaLabHint')}</div>

      {lockedGroupId && lockedGroupId === DEFAULT_LIVE_GROUP_ID ? (
        <div className="config-hint" style={{ marginTop: '0.5rem' }}>
          {t('config.personaLabLiveGroupBlocked')}
        </div>
      ) : !lockedGroupId && eligible.length === 0 ? (
        <div className="config-hint" style={{ marginTop: '0.5rem' }}>
          {t('config.personaLabNoGroups')}
        </div>
      ) : (
        <>
          {!lockedGroupId && (
            <div className="config-form" style={{ marginTop: '0.75rem', marginBottom: '12px' }}>
              <div className="config-form-label">{t('import.memoryGroup')}</div>
              <select
                className="config-input"
                value={groupId}
                onChange={e => setGroupId(e.target.value)}
              >
                <option value="">{t('config.personaLabSelect')}</option>
                {eligible.map(g => (
                  <option key={g.id} value={g.id}>{g.label || g.id}</option>
                ))}
              </select>
            </div>
          )}

          {groupId && groupId !== DEFAULT_LIVE_GROUP_ID && (
            <>
              <div className="config-form" style={{ marginBottom: '12px' }}>
                <div className="config-form-label">
                  {t('chat.sessionPersona')}
                  {persona && (
                    <span className="config-badge" style={{ marginLeft: '0.5rem' }}>{sourceLabel}</span>
                  )}
                  {typeof persona?.calibration_score === 'number' && (
                    <span className="config-badge config-badge-ok" style={{ marginLeft: '0.5rem' }}>
                      {t('chat.personaCalibrationScore')} {Math.round(persona.calibration_score)}
                    </span>
                  )}
                </div>
                <p className="config-hint" style={{ whiteSpace: 'pre-wrap' }}>
                  {persona?.anchor || t('chat.sessionPersonaEmpty')}
                </p>
              </div>

              <div className="config-form" style={{ marginBottom: '12px' }}>
                <div className="config-form-label">{t('config.personaLabSampleLabel')}</div>
                <textarea
                  className="config-input config-input-full"
                  rows={6}
                  value={sampleText}
                  onChange={e => setSampleText(e.target.value)}
                  placeholder={t('config.personaLabSamplePlaceholder')}
                />
                {sampleText.trim() && (
                  <p className={`config-hint${preview?.mode === 'corpus' && preview.corpus_sufficient === false ? ' import-calib-warn' : ''}`}>
                    {previewStatusLine()}
                  </p>
                )}
                {(preview?.warnings ?? []).map((w, i) => (
                  <p key={i} className="config-hint import-calib-warn">{w}</p>
                ))}
              </div>

              <div className="config-form" style={{ marginBottom: '12px' }}>
                <div className="config-form-label">{t('config.personaLabModeLabel')}</div>
                <select
                  className="config-input"
                  value={modeOverride}
                  onChange={e => setModeOverride(e.target.value as ModeOverride)}
                >
                  <option value="auto">{t('config.personaLabModeAuto')}</option>
                  <option value="dialogue">{t('config.personaLabModeDialogue')}</option>
                  <option value="corpus">{t('config.personaLabModeCorpus')}</option>
                </select>
              </div>

              {needsSpeakerPick && (preview?.speakers ?? []).length > 0 && (
                <div className="config-form" style={{ marginBottom: '12px' }}>
                  <div className="config-form-label">{t('config.personaLabSpeakerLabel')}</div>
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.75rem' }}>
                    {(preview?.speakers ?? []).map(s => (
                      <label key={s.name} className="config-hint" style={{ cursor: 'pointer' }}>
                        <input
                          type="radio"
                          name="personaSpeaker"
                          value={s.name}
                          checked={personaSpeaker === s.name}
                          onChange={() => setPersonaSpeaker(s.name)}
                          style={{ marginRight: '0.35rem' }}
                        />
                        {s.name}
                      </label>
                    ))}
                  </div>
                </div>
              )}

              <div
                className="config-form"
                style={{ flexDirection: 'row', alignItems: 'center', gap: '0.75rem', flexWrap: 'wrap' }}
              >
                <button
                  type="button"
                  className="config-btn"
                  disabled={calibrating || calibrateBlocked}
                  onClick={() => { void runCalibration('continue') }}
                  title={t('config.personaLabContinueHint')}
                >
                  {calibrating ? t('import.calibrating') : t('config.personaLabContinue')}
                </button>
                <button
                  type="button"
                  className="config-btn"
                  disabled={calibrating || calibrateBlocked}
                  onClick={() => { void runCalibration('fresh') }}
                  title={t('config.personaLabFreshHint')}
                >
                  {freshConfirm ? t('config.personaLabFreshConfirmBtn') : t('config.personaLabFresh')}
                </button>
                <span className="config-hint">{t('config.personaLabRunCost')}</span>
                {calibrateBlocked && needsSpeakerPick && (
                  <span className="config-hint import-calib-warn">{t('config.personaLabPickSpeaker')}</span>
                )}
                {msg && <span className="config-msg">{msg}</span>}
              </div>
              <p className="config-hint" style={{ marginTop: '0.35rem' }}>
                {freshConfirm ? t('config.personaLabFreshConfirm') : t('config.personaLabStrategyHint')}
              </p>

              {calibration && (
                <div className="import-calib-report" style={{ marginTop: '0.75rem' }}>
                  {calibration.converged && (
                    <p className="import-memory-hint import-calib-warn">
                      {calibration.convergence_hint || t('config.personaLabConverged')}
                    </p>
                  )}
                  <div className="import-result-lbl">
                    {pending ? t('import.calibratePending') : String(calibration.status ?? '')}
                    {calibration.sample_mode && (
                      <span> · {calibration.sample_mode === 'corpus'
                        ? t('config.personaLabModeCorpus')
                        : t('config.personaLabModeDialogue')}</span>
                    )}
                    {typeof calibration.score === 'number' && (
                      <span> · {t('import.calibrateScore')} {Math.round(calibration.score)}</span>
                    )}
                    {typeof calibration.rounds_used === 'number' && (
                      <span> · {t('config.personaLabRounds')} {calibration.rounds_used}</span>
                    )}
                    {typeof calibration.surface_obj === 'number' && (
                      <span> · {t('config.personaLabSurfaceObj')} {Math.round(calibration.surface_obj)}</span>
                    )}
                    {typeof calibration.holdout_size === 'number' && (
                      <span> · {t('config.personaLabHoldout')} {calibration.holdout_size}</span>
                    )}
                  </div>
                  {belowMin && (
                    <p className="import-memory-hint import-calib-warn">{t('import.calibrateBelowMin')}</p>
                  )}
                  {typeof calibration.skipped_holdout === 'number' && calibration.skipped_holdout > 0 && (
                    <p className="import-memory-hint">
                      {t('import.calibrateSkippedHoldout')}: {calibration.skipped_holdout}
                    </p>
                  )}
                  {(calibration.weak_modules ?? calibration.diagnostic?.weak_modules ?? []).length > 0 && (
                    <p className="import-memory-hint">
                      {t('config.personaLabWeakModules')}:{' '}
                      {(calibration.weak_modules ?? calibration.diagnostic?.weak_modules ?? []).join(', ')}
                    </p>
                  )}
                  {calibration.pending_modules && (
                    <div className="import-calib-dims" style={{ marginTop: '0.5rem' }}>
                      <span className="import-result-lbl">{t('config.personaLabModules')}</span>
                      <ul>
                        {(['core', 'voice', 'posture', 'boundary', 'surface'] as const).map(key => {
                          const val = calibration.pending_modules?.[key]
                          if (!val || typeof val !== 'string') return null
                          return (
                            <li key={key}>
                              <strong>{t(MODULE_LABEL_KEYS[key])}</strong>: {val}
                            </li>
                          )
                        })}
                        {(calibration.pending_modules.catchphrase ?? []).length > 0 && (
                          <li>
                            <strong>{t('config.personaLabModuleCatchphrase')}</strong>:{' '}
                            {(calibration.pending_modules.catchphrase ?? []).map(formatCatchphraseModule).join('、')}
                          </li>
                        )}
                      </ul>
                      {moduleSuggestionEntries(calibration).length > 0 && (
                        <ul style={{ marginTop: '0.35rem' }}>
                          {moduleSuggestionEntries(calibration).map(([k, v]) => (
                            <li key={k}>
                              <strong>{t('config.personaLabModuleSuggestion')}</strong> ({k}): {v}
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  )}
                  {!calibration.pending_modules && calibration.pending_blocks && (
                    <div className="import-calib-dims" style={{ marginTop: '0.5rem' }}>
                      <span className="import-result-lbl">{t('config.personaLabBlocks')}</span>
                      <ul>
                        {calibration.pending_blocks.identity && (
                          <li><strong>{t('config.personaLabBlockIdentity')}</strong>: {calibration.pending_blocks.identity}</li>
                        )}
                        {calibration.pending_blocks.voice && (
                          <li><strong>{t('config.personaLabBlockVoice')}</strong>: {calibration.pending_blocks.voice}</li>
                        )}
                        {calibration.pending_blocks.rhythm && (
                          <li><strong>{t('config.personaLabBlockRhythm')}</strong>: {calibration.pending_blocks.rhythm}</li>
                        )}
                        {calibration.pending_blocks.surface && (
                          <li><strong>{t('config.personaLabBlockSurface')}</strong>: {calibration.pending_blocks.surface}</li>
                        )}
                        {(calibration.pending_blocks.catchphrase ?? []).length > 0 && (
                          <li>
                            <strong>{t('config.personaLabBlockCatchphrase')}</strong>:{' '}
                            {(calibration.pending_blocks.catchphrase ?? []).join('、')}
                          </li>
                        )}
                      </ul>
                      {calibration.block_suggestions && Object.keys(calibration.block_suggestions).length > 0 && (
                        <ul style={{ marginTop: '0.35rem' }}>
                          {Object.entries(calibration.block_suggestions).map(([k, v]) => (
                            v ? (
                              <li key={k}>
                                <strong>{t('config.personaLabBlockSuggestion')}</strong> ({k}): {v}
                              </li>
                            ) : null
                          ))}
                        </ul>
                      )}
                    </div>
                  )}
                  {!calibration.pending_modules && !calibration.pending_blocks && calibration.pending_tone_anchor && (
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
                  {(calibration.candidates ?? []).length > 1 && (
                    <div className="import-calib-dims" style={{ marginTop: '0.5rem' }}>
                      <span className="import-result-lbl">{t('config.personaLabCandidates')}</span>
                      <ul>
                        {(calibration.candidates ?? []).map((c, i) => (
                          <li key={i}>
                            {c.label}: {typeof c.score === 'number' ? Math.round(c.score) : '-'}
                            {c.anchor_preview ? ` · ${c.anchor_preview}` : ''}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                  {historyRows.length > 0 && (
                    <div className="import-calib-dims" style={{ marginTop: '0.5rem' }}>
                      <span className="import-result-lbl">{t('config.personaLabHistory')}</span>
                      <ul>
                        {historyRows.slice(-8).map((h: CalibrationHistoryEntry, i: number) => (
                          <li key={i}>
                            {typeof h.score === 'number' ? Math.round(h.score) : '-'}
                            {h.strategy ? ` (${h.strategy})` : ''}
                            {h.ts ? ` · ${h.ts.slice(0, 16)}` : ''}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                  {(calibration.samples || []).map((s, i) => (
                    <div key={i} className="import-calib-sample">
                      {isCorpusResult && s.probe && (
                        <p className="import-memory-hint">{t('config.personaLabProbe')}: {s.probe}</p>
                      )}
                      {!isCorpusResult && s.user && (
                        <p className="import-memory-hint">Q: {s.user}</p>
                      )}
                      <div className="import-calib-pair">
                        <div>
                          <div className="import-result-lbl">
                            {isCorpusResult ? t('config.personaLabRefExcerpt') : t('import.calibrateRef')}
                          </div>
                          <p>{isCorpusResult ? s.reference_excerpt : s.reference}</p>
                        </div>
                        <div>
                          <div className="import-result-lbl">{t('import.calibrateTrial')}</div>
                          <p>{s.trial}</p>
                        </div>
                      </div>
                    </div>
                  ))}
                  {pending && (
                    <div
                      className="config-form"
                      style={{ flexDirection: 'row', gap: '0.75rem', flexWrap: 'wrap', marginTop: '0.5rem' }}
                    >
                      <button
                        type="button"
                        className="config-btn config-btn-sm"
                        disabled={applying}
                        onClick={() => { void decide('apply') }}
                      >
                        {t('import.calibrateApply')}
                      </button>
                      <button
                        type="button"
                        className="config-btn config-btn-sm"
                        disabled={applying}
                        onClick={() => { void decide('reject') }}
                      >
                        {t('import.calibrateReject')}
                      </button>
                      <button
                        type="button"
                        className="config-btn config-btn-sm"
                        disabled={calibrating}
                        onClick={() => { void runCalibration('continue') }}
                      >
                        {t('import.calibrateRerun')}
                      </button>
                    </div>
                  )}
                </div>
              )}
            </>
          )}
        </>
      )}
    </section>
  )
}
