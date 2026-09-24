import { useState, useEffect } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { api, auth } from '../lib/api'
import {
  queryKeys,
  useChainsSettingsQuery,
  useConfigQuery,
  useStatusQuery,
  useSurfacingSettingsQuery,
} from '../lib/queries'
import { useT } from '../contexts/LanguageContext'
import { BUDGET_PRESET_META } from '../lib/budgetPresets'
import { MemoryBudgetPanel } from './MemoryBudgetPanel'
import { ScenePresetPanel } from './ScenePresetPanel'
import { BudgetUsageDebugPanel } from './BudgetUsageDebugPanel'
import { SurfacingPreviewPanel } from './SurfacingPreviewPanel'
import { ConflictReportPanel } from './ConflictReportPanel'
import { TestPage } from './TestPage'

const LLM_PRESET_MODELS = [
  'deepseek-chat',
  'deepseek-reasoner',
  'deepseek-v4-flash',
  'deepseek-v4-pro',
  'qwen38-local',
]

export function ConfigPage() {
  const { t } = useT()
  const queryClient = useQueryClient()
  const { data: status = null, isLoading: statusLoading } = useStatusQuery()
  const { data: runtimeConfig = null } = useConfigQuery()
  const { data: chainsSettings = null } = useChainsSettingsQuery()
  const { data: surfacingSettings = null } = useSurfacingSettingsQuery()
  const loading = statusLoading

  // --- LLM config state ---
  const [llmModel, setLlmModel] = useState('deepseek-chat')
  const [llmCustomModel, setLlmCustomModel] = useState('')
  const [llmCustomMode, setLlmCustomMode] = useState(false)
  const [llmBaseUrl, setLlmBaseUrl] = useState('https://api.deepseek.com/v1')
  const [llmApiKey, setLlmApiKey] = useState('')
  const [llmConfigured, setLlmConfigured] = useState(false)
  const [configSaving, setConfigSaving] = useState(false)
  const [configMsg, setConfigMsg] = useState('')
  const [configMsgOk, setConfigMsgOk] = useState(false)

  // --- Vector search toggle ---
  const [embeddingEnabled, setEmbeddingEnabled] = useState(false)
  const [embeddingToggling, setEmbeddingToggling] = useState(false)

  // --- Existing state ---
  const [curPwd, setCurPwd]       = useState('')
  const [newPwd, setNewPwd]       = useState('')
  const [newPwd2, setNewPwd2]     = useState('')
  const [pwdMsg, setPwdMsg]       = useState('')
  const [pwdOk, setPwdOk]         = useState(false)
  const [pwdSaving, setPwdSaving] = useState(false)
  const [extractionSort, setExtractionSort] = useState<'narrative' | 'timeline' | 'by_topic'>('narrative')
  const [sortSaving, setSortSaving] = useState(false)
  const [sortMsg, setSortMsg] = useState('')
  const [autoSurface, setAutoSurface] = useState(true)
  const [surfaceSaving, setSurfaceSaving] = useState(false)
  const [surfaceMsg, setSurfaceMsg] = useState('')
  const [lastAppliedPreset, setLastAppliedPreset] = useState<string | null>(null)

  useEffect(() => {
    api.getContextBudgetSettings()
      .then(s => setLastAppliedPreset(s.last_applied_preset ?? null))
      .catch(() => { /* optional */ })
  }, [])

  useEffect(() => {
    if (!status && !chainsSettings && !surfacingSettings && !runtimeConfig) return
    if (chainsSettings?.extraction_sort) setExtractionSort(chainsSettings.extraction_sort)
    if (surfacingSettings) setAutoSurface(!!surfacingSettings.auto_surface_on_message)
    if (status) setEmbeddingEnabled(!!status.embedding_enabled)

    const llmInfo = runtimeConfig?.dehydration ?? status?.config_summary?.llm
    if (llmInfo?.model) {
      const modelLower = llmInfo.model.toLowerCase()
      if (LLM_PRESET_MODELS.includes(modelLower)) {
        setLlmModel(modelLower)
        setLlmCustomMode(false)
      } else {
        setLlmCustomModel(llmInfo.model)
        setLlmCustomMode(true)
      }
    }
    if (llmInfo?.base_url) setLlmBaseUrl(llmInfo.base_url)
    const configured = runtimeConfig?.dehydration?.api_key_configured
      ?? status?.config_summary?.llm?.configured
      ?? false
    setLlmConfigured(!!configured)
  }, [status, chainsSettings, surfacingSettings, runtimeConfig])

  async function saveLlmConfig() {
    setConfigSaving(true)
    setConfigMsg('')
    setConfigMsgOk(false)
    try {
      const model = llmCustomMode ? llmCustomModel.trim() : llmModel
      if (!model) {
        setConfigMsg(t('config.configSaveFailed'))
        setConfigSaving(false)
        return
      }
      const payload: Record<string, unknown> = {
        dehydration: {
          model,
          base_url: llmBaseUrl.trim() || 'https://api.deepseek.com/v1',
        },
      }
      if (llmApiKey.trim()) {
        (payload.dehydration as Record<string, unknown>).api_key = llmApiKey.trim()
      }
      await api.updateConfig(payload as any)
      setConfigMsg(t('config.configSaved'))
      setConfigMsgOk(true)
      setLlmConfigured(true)

      await queryClient.invalidateQueries({ queryKey: queryKeys.config })
      setLlmApiKey('')
    } catch (e: unknown) {
      setConfigMsg(e instanceof Error ? e.message : t('config.configSaveFailed'))
    } finally {
      setConfigSaving(false)
    }
  }

  async function toggleEmbedding() {
    setEmbeddingToggling(true)
    const newVal = !embeddingEnabled
    try {
      await api.updateEmbeddingEnabled(newVal)
      setEmbeddingEnabled(newVal)
      await queryClient.invalidateQueries({ queryKey: queryKeys.status })
    } catch (e: unknown) {
      // revert on error
      setEmbeddingEnabled(!newVal)
      console.error('Toggle embedding failed:', e)
    } finally {
      setEmbeddingToggling(false)
    }
  }

  async function saveAutoSurface(enabled: boolean) {
    setSurfaceSaving(true)
    setSurfaceMsg('')
    setAutoSurface(enabled)
    try {
      await api.updateSurfacingSettings({ auto_surface_on_message: enabled })
      await queryClient.invalidateQueries({ queryKey: queryKeys.surfacingSettings })
      setSurfaceMsg(enabled ? t('config.autoSurfaceOn') : t('config.autoSurfaceOff'))
    } catch (e: unknown) {
      setSurfaceMsg(e instanceof Error ? e.message : t('common.saveFailed'))
    } finally {
      setSurfaceSaving(false)
    }
  }

  async function saveExtractionSort(mode: 'narrative' | 'timeline' | 'by_topic') {
    setSortSaving(true)
    setSortMsg('')
    setExtractionSort(mode)
    try {
      await api.updateChainsSettings({ extraction_sort: mode })
      await queryClient.invalidateQueries({ queryKey: queryKeys.chainsSettings })
      setSortMsg(
        mode === 'narrative'
          ? t('config.sortNarrative')
          : mode === 'timeline'
            ? t('config.sortTimeline')
            : t('config.sortByTopic'),
      )
    } catch (e: any) {
      setSortMsg(e.message || t('common.saveFailed'))
    } finally {
      setSortSaving(false)
    }
  }

  async function changePassword() {
    setPwdMsg('')
    setPwdOk(false)
    if (newPwd.length < 6) { setPwdMsg(t('config.passwordMin6')); return }
    if (newPwd !== newPwd2) { setPwdMsg(t('config.passwordMismatch')); return }
    setPwdSaving(true)
    try {
      await auth.changePassword(curPwd, newPwd)
      setPwdMsg(t('config.passwordUpdated'))
      setPwdOk(true)
      setCurPwd(''); setNewPwd(''); setNewPwd2('')
    } catch (e: any) {
      setPwdMsg(e.message || t('config.changeFailed'))
    } finally {
      setPwdSaving(false)
    }
  }

  const activePresetKey = lastAppliedPreset
  const activePresetMeta = activePresetKey ? BUDGET_PRESET_META[activePresetKey] : null
  const activePresetShort = activePresetMeta
    ? t(activePresetMeta.labelKey)
    : t('config.currentPresetCustomShort')

  function scrollToScenePreset() {
    document.getElementById('scene-preset-panel')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }

  return (
    <div className="page config-page">
      <h2 className="page-title">{t('config.title')}</h2>

      {loading ? (
        <div className="loading-text">{t('common.loading')}</div>
      ) : (
        <>
          {/* ---- LLM / Embedding Section (top) ---- */}
          <section className="config-section">
            <div className="config-section-title">{t('config.llmEmbedding')}</div>

            {/* LLM Model selector */}
            <div className="config-form" style={{ marginBottom: '12px' }}>
              <div className="config-form-label">{t('config.llmModel')}</div>
              {!llmCustomMode ? (
                <div className="model-btn-group">
                  {LLM_PRESET_MODELS.map(m => (
                    <button
                      key={m}
                      type="button"
                      className={`filter-btn${llmModel === m ? ' active' : ''}`}
                      onClick={() => {
                        setLlmModel(m)
                        const url = Object.values(runtimeConfig?.llm_providers || {}).find(p =>
                          (p.models || []).some(name => name.toLowerCase() === m.toLowerCase()),
                        )?.base_url
                        if (url) setLlmBaseUrl(url)
                      }}
                    >
                      {m.toUpperCase()}
                    </button>
                  ))}
                  <button
                    type="button"
                    className="filter-btn filter-btn-more"
                    onClick={() => setLlmCustomMode(true)}
                  >
                    {t('config.customModel')}
                  </button>
                </div>
              ) : (
                <div className="config-form-row">
                  <input
                    className="config-input"
                    type="text"
                    value={llmCustomModel}
                    onChange={e => setLlmCustomModel(e.target.value)}
                    placeholder={t('config.modelPlaceholder')}
                  />
                  <button
                    type="button"
                    className="config-btn config-btn-sm"
                    onClick={() => setLlmCustomMode(false)}
                  >
                    {t('config.modelPresets')}
                  </button>
                </div>
              )}
            </div>

            {/* API Base URL */}
            <div className="config-form" style={{ marginBottom: '12px' }}>
              <div className="config-form-label">{t('config.llmApiBaseUrl')}</div>
              <input
                className="config-input config-input-full"
                type="text"
                value={llmBaseUrl}
                onChange={e => setLlmBaseUrl(e.target.value)}
                placeholder={t('config.llmApiBaseUrlPlaceholder')}
              />
            </div>

            {/* API Key input */}
            <div className="config-form" style={{ marginBottom: '12px' }}>
              <div className="config-form-label">{t('config.llmApi')}</div>
              <div className="config-form-row">
                <input
                  className="config-input config-input-flex"
                  type="password"
                  value={llmApiKey}
                  onChange={e => setLlmApiKey(e.target.value)}
                  placeholder={llmConfigured ? '••••••••' : t('config.llmApiPlaceholder')}
                />
                {llmConfigured && (
                  <span className="config-badge config-badge-ok">{t('common.configured')}</span>
                )}
              </div>
            </div>

            {/* Save button */}
            <div className="config-form" style={{ flexDirection: 'row', alignItems: 'center', gap: '0.75rem' }}>
              <button className="config-btn" onClick={saveLlmConfig} disabled={configSaving}>
                {configSaving ? '…' : t('config.saveConfig')}
              </button>
              {configMsg && (
                <div className={`config-msg${configMsgOk ? ' ok' : ''}`}>{configMsg}</div>
              )}
            </div>
          </section>

          {/* ---- System Status (with clickable vector search) ---- */}
          <section className="config-section">
            <div className="config-section-title">{t('config.systemStatus')}</div>
            <div className="config-grid">
              <div className="config-cell">
                <div className="config-cell-lbl">{t('config.version')}</div>
                <div className="config-cell-val">{status?.version || '—'}</div>
              </div>
              <div className="config-cell">
                <div className="config-cell-lbl">{t('config.vectorSearch')}</div>
                <div className="config-cell-val">
                  <span
                    className="config-toggle-text"
                    role="button"
                    tabIndex={0}
                    onClick={toggleEmbedding}
                    onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') toggleEmbedding() }}
                  >
                    {embeddingToggling ? '…' : (embeddingEnabled ? t('common.enabled') : t('common.disabled'))}
                  </span>
                </div>
              </div>
              <button
                type="button"
                className="config-cell config-cell-clickable"
                onClick={scrollToScenePreset}
              >
                <div className="config-cell-lbl">{t('config.activePreset')}</div>
                <div className="config-cell-val">{activePresetShort}</div>
              </button>
            </div>
            <p className="config-hint">{t('config.decayExplainHint')}</p>
          </section>

          {/* ---- Memory Surfacing ---- */}
          <section className="config-section">
            <div className="config-section-title">{t('config.memorySurfacing')}</div>
            <div className="config-hint">{t('config.surfacingHint')}</div>
            <div className="config-form" style={{ flexDirection: 'row', flexWrap: 'wrap', gap: '0.75rem' }}>
              <button
                type="button"
                className={`filter-btn${autoSurface ? ' active' : ''}`}
                disabled={surfaceSaving}
                onClick={() => saveAutoSurface(true)}
              >
                {t('config.enableAutoSurface')}
              </button>
              <button
                type="button"
                className={`filter-btn${!autoSurface ? ' active' : ''}`}
                disabled={surfaceSaving}
                onClick={() => saveAutoSurface(false)}
              >
                {t('config.disableAutoSurface')}
              </button>
            </div>
            {surfaceMsg && <div className="config-hint" style={{ marginTop: '0.5rem' }}>{surfaceMsg}</div>}
          </section>

          {/* ---- Extraction Sort (product: narrative only) ---- */}
          <section className="config-section">
            <div className="config-section-title">{t('config.extractionSort')}</div>
            <div className="config-hint">{t('config.extractionHint')}</div>
            <div className="config-form" style={{ flexDirection: 'row', flexWrap: 'wrap', gap: '0.75rem' }}>
              <button
                type="button"
                className={`filter-btn${extractionSort === 'narrative' ? ' active' : ''}`}
                disabled={sortSaving}
                onClick={() => saveExtractionSort('narrative')}
              >
                {t('config.narrative')}
              </button>
            </div>
            {extractionSort !== 'narrative' && (
              <div className="config-hint" style={{ marginTop: '0.5rem' }}>
                {t('config.extractionDebugActive', {
                  mode: extractionSort === 'timeline' ? t('config.timeline') : t('config.byTopic'),
                })}
              </div>
            )}
            {sortMsg && <div className="config-hint" style={{ marginTop: '0.5rem' }}>{sortMsg}</div>}
          </section>

          {/* ---- Memory budget (#42 / #38) ---- */}
          <section className="config-section">
            <div className="config-section-title">{t('config.memoryBudget')}</div>
            <div className="config-hint">{t('config.memoryBudgetHint')}</div>
            <MemoryBudgetPanel />
          </section>

          {/* ---- Scene presets ---- */}
          <section className="config-section">
            <div className="config-section-title">{t('config.scenePreset')}</div>
            <ScenePresetPanel />
          </section>

          {/* ---- Conflict report (#39 / #38) ---- */}
          <section className="config-section">
            <div className="config-section-title">{t('config.conflicts')}</div>
            <div className="config-hint">{t('config.conflictsHint')}</div>
            <ConflictReportPanel />
          </section>

          {/* ---- Debug tools ---- */}
          <section className="config-section config-debug-section">
            <div className="config-section-title">{t('config.debugTools')}</div>
            <div className="config-form-label">{t('config.surfacingPreview')}</div>
            <SurfacingPreviewPanel />
            <div className="config-form-label" style={{ marginTop: '1rem' }}>{t('config.budgetUsageDebug')}</div>
            <BudgetUsageDebugPanel />
            <div className="config-form-label" style={{ marginTop: '1rem' }}>{t('config.extractionDebug')}</div>
            <div className="config-hint">{t('config.extractionDebugHint')}</div>
            <div className="config-form" style={{ flexDirection: 'row', flexWrap: 'wrap', gap: '0.75rem' }}>
              <button
                type="button"
                className={`filter-btn${extractionSort === 'timeline' ? ' active' : ''}`}
                disabled={sortSaving}
                onClick={() => saveExtractionSort('timeline')}
              >
                {t('config.timeline')}
              </button>
              <button
                type="button"
                className={`filter-btn${extractionSort === 'by_topic' ? ' active' : ''}`}
                disabled={sortSaving}
                onClick={() => saveExtractionSort('by_topic')}
              >
                {t('config.byTopic')}
              </button>
            </div>
            {status?.buckets_dir && (
              <div className="config-hint" style={{ marginTop: '0.75rem' }}>
                {t('config.storageDir')}: <code>{status.buckets_dir}</code>
                {status.lab_store ? ` · ${t('test.labActive')}` : ''}
              </div>
            )}
            <TestPage embedded />
          </section>

          {/* ---- Password ---- */}
          <section className="config-section">
            <div className="config-section-title">{t('config.accessPassword')}</div>
            {status?.using_env_password ? (
              <div className="config-hint" dangerouslySetInnerHTML={{ __html: t('config.envPasswordHint') }} />
            ) : (
              <div className="config-form">
                <input className="config-input" type="password" placeholder={t('config.currentPassword')}
                  value={curPwd} onChange={e => setCurPwd(e.target.value)} />
                <input className="config-input" type="password" placeholder={t('config.newPassword')}
                  value={newPwd} onChange={e => setNewPwd(e.target.value)} />
                <input className="config-input" type="password" placeholder={t('config.confirmNewPassword')}
                  value={newPwd2} onChange={e => setNewPwd2(e.target.value)} />
                <button className="config-btn" onClick={changePassword} disabled={pwdSaving}>
                  {pwdSaving ? '…' : t('config.changePassword')}
                </button>
                {pwdMsg && <div className={`config-msg${pwdOk ? ' ok' : ''}`}>{pwdMsg}</div>}
              </div>
            )}
          </section>
        </>
      )}
    </div>
  )
}
