import { useState, useEffect } from 'react'
import { api, auth, type SystemStatus } from '../lib/api'
import { useT } from '../contexts/LanguageContext'

export function ConfigPage() {
  const { t } = useT()
  const [status, setStatus]       = useState<SystemStatus | null>(null)
  const [loading, setLoading]     = useState(true)
  const [vaultPath, setVaultPath] = useState('')
  const [vaultMsg, setVaultMsg]   = useState('')
  const [vaultSaving, setVaultSaving] = useState(false)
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

  useEffect(() => {
    setLoading(true)
    Promise.all([
      api.status(),
      api.getHostVault().catch(() => ({ value: '' })),
      api.chainsSettings().catch(() => null),
      api.surfacingSettings().catch(() => null),
    ])
      .then(([s, v, chains, surf]) => {
        setStatus(s)
        setVaultPath(v.value || '')
        if (chains?.extraction_sort) setExtractionSort(chains.extraction_sort)
        if (surf) setAutoSurface(!!surf.auto_surface_on_message)
      })
      .catch(() => setStatus(null))
      .finally(() => setLoading(false))
  }, [])

  async function saveAutoSurface(enabled: boolean) {
    setSurfaceSaving(true)
    setSurfaceMsg('')
    setAutoSurface(enabled)
    try {
      await api.updateSurfacingSettings({ auto_surface_on_message: enabled })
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

  async function saveVault() {
    setVaultSaving(true)
    setVaultMsg('')
    try {
      const res = await api.setHostVault(vaultPath.trim())
      setVaultMsg(res.note || t('common.saved'))
    } catch (e: any) {
      setVaultMsg(e.message || t('common.saveFailed'))
    } finally {
      setVaultSaving(false)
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

  const b = status?.buckets || {}
  const total = b.total ?? ((b.permanent || 0) + (b.dynamic || 0) + (b.feel || 0))

  return (
    <div className="page config-page">
      <h2 className="page-title">{t('config.title')}</h2>

      {loading ? (
        <div className="loading-text">{t('common.loading')}</div>
      ) : (
        <>
          <section className="config-section">
            <div className="config-section-title">{t('config.systemStatus')}</div>
            <div className="config-grid">
              <div className="config-cell">
                <div className="config-cell-lbl">{t('config.version')}</div>
                <div className="config-cell-val">{status?.version || '—'}</div>
              </div>
              <div className="config-cell">
                <div className="config-cell-lbl">{t('config.totalMemories')}</div>
                <div className="config-cell-val">{t('common.memoriesCount', { n: total })}</div>
              </div>
              <div className="config-cell">
                <div className="config-cell-lbl">{t('config.typeDistribution')}</div>
                <div className="config-cell-val config-cell-sm">
                  {t('config.typeDynamic')} {b.dynamic ?? 0} · {t('config.typePermanent')} {b.permanent ?? 0} · feel {b.feel ?? 0} · {t('config.typeArchive')} {b.archive ?? 0}
                </div>
              </div>
              <div className="config-cell">
                <div className="config-cell-lbl">{t('config.vectorSearch')}</div>
                <div className="config-cell-val">
                  {status?.embedding_enabled ? t('common.enabled') : t('common.disabled')}
                </div>
              </div>
              <div className="config-cell">
                <div className="config-cell-lbl">{t('config.decayEngine')}</div>
                <div className="config-cell-val">{status?.decay_engine || '—'}</div>
              </div>
              <div className="config-cell">
                <div className="config-cell-lbl">{t('config.storageDir')}</div>
                <div className="config-cell-val config-cell-sm">{status?.buckets_dir || '—'}</div>
              </div>
              {status?.subjective_time?.mode && (
                <div className="config-cell">
                  <div className="config-cell-lbl">{t('config.sessionMode')}</div>
                  <div className="config-cell-val config-cell-sm">
                    {status.subjective_time.mode}
                    {status?.config_summary?.session_mode_map?.[status.subjective_time.mode]
                      ? ` → ${status.config_summary.session_mode_map[status.subjective_time.mode]}`
                      : ''}
                  </div>
                </div>
              )}
            </div>
          </section>

          {status?.config_summary && (
            <section className="config-section">
              <div className="config-section-title">{t('config.llmEmbedding')}</div>
              <div className="config-grid">
                <div className="config-cell">
                  <div className="config-cell-lbl">{t('config.chatModel')}</div>
                  <div className="config-cell-val config-cell-sm">
                    {status.config_summary.llm?.model || '—'}
                  </div>
                </div>
                <div className="config-cell">
                  <div className="config-cell-lbl">{t('config.llmApi')}</div>
                  <div className="config-cell-val config-cell-sm">
                    {status.config_summary.llm?.configured ? t('common.configured') : t('common.notConfigured')}
                    {' · '}{status.config_summary.llm?.api_key}
                  </div>
                </div>
                <div className="config-cell">
                  <div className="config-cell-lbl">{t('config.embedding')}</div>
                  <div className="config-cell-val config-cell-sm">
                    {status.config_summary.embedding?.enabled ? t('common.enabled') : t('common.disabled')}
                    {' · '}{status.config_summary.embedding?.model}
                  </div>
                </div>
                <div className="config-cell config-cell-wide">
                  <div className="config-cell-lbl">{t('config.configHint')}</div>
                  <div className="config-cell-val config-cell-sm">
                    {status.config_summary.embedding?.setup_hint}
                  </div>
                </div>
              </div>
            </section>
          )}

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
            {sortMsg && <div className="config-hint" style={{ marginTop: '0.5rem' }}>{sortMsg}</div>}
          </section>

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

          <section className="config-section">
            <div className="config-section-title">{t('config.hostVault')}</div>
            <div className="config-hint" dangerouslySetInnerHTML={{ __html: t('config.hostVaultHint') }} />
            <div className="config-form config-form-row">
              <input
                className="config-input"
                type="text"
                placeholder={t('config.vaultPlaceholder')}
                value={vaultPath}
                onChange={e => setVaultPath(e.target.value)}
              />
              <button className="config-btn" onClick={saveVault} disabled={vaultSaving}>
                {vaultSaving ? '…' : t('common.save')}
              </button>
            </div>
            {vaultMsg && <div className="config-msg ok">{vaultMsg}</div>}
          </section>
        </>
      )}
    </div>
  )
}
