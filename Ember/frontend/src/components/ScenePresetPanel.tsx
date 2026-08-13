import { useEffect, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { api } from '../lib/api'
import { BUDGET_PRESET_META } from '../lib/budgetPresets'
import { useT } from '../contexts/LanguageContext'

/** Scene preset picker — uses /api/context/preset/* */
export function ScenePresetPanel() {
  const { t } = useT()
  const queryClient = useQueryClient()
  const [presets, setPresets] = useState<string[]>([])
  const [current, setCurrent] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [msg, setMsg] = useState('')
  const [presetPreview, setPresetPreview] = useState<{
    name: string
    changes: Array<{ key: string; from: unknown; to: unknown }>
  } | null>(null)

  async function load() {
    setLoading(true)
    try {
      const data = await api.getContextBudgetSettings()
      setPresets(data.presets || [])
      setCurrent(data.last_applied_preset ?? null)
    } catch (e: unknown) {
      setMsg(e instanceof Error ? e.message : t('common.loadFailed'))
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void load()
  }, [])

  async function requestPreset(name: string) {
    try {
      const preview = await api.previewContextPreset(name)
      setPresetPreview({ name, changes: preview.changes ?? [] })
    } catch (e: unknown) {
      setMsg(e instanceof Error ? e.message : t('common.loadFailed'))
    }
  }

  async function applyPreset(name: string) {
    setSaving(true)
    setMsg('')
    setPresetPreview(null)
    try {
      await api.applyContextPreset(name)
      await load()
      setMsg(t('config.presetApplied'))
      await queryClient.invalidateQueries({ queryKey: ['context-budget'] })
    } catch (e: unknown) {
      setMsg(e instanceof Error ? e.message : t('common.saveFailed'))
    } finally {
      setSaving(false)
    }
  }

  if (loading) {
    return <div className="loading-text">{t('common.loading')}</div>
  }

  return (
    <div className="scene-preset-panel" id="scene-preset-panel">
      <div className="config-hint">{t('config.scenePresetHint')}</div>
      {presets.length === 0 ? (
        <div className="config-hint">{t('config.scenePresetEmpty')}</div>
      ) : (
        <div className="preset-btn-grid">
          {presets.map(p => {
            const meta = BUDGET_PRESET_META[p]
            const isActive = current === p
            return (
              <button
                key={p}
                type="button"
                className={`preset-card-btn${isActive ? ' active' : ''}`}
                disabled={saving}
                onClick={() => requestPreset(p)}
              >
                <span className="preset-card-title">{meta ? t(meta.labelKey) : p}</span>
                {meta && <span className="preset-card-desc">{t(meta.descKey)}</span>}
              </button>
            )
          })}
        </div>
      )}

      {presetPreview && (
        <div className="preset-preview-dialog" role="dialog">
          <div className="preset-preview-title">
            {t('config.presetPreviewTitle', {
              name: BUDGET_PRESET_META[presetPreview.name]
                ? t(BUDGET_PRESET_META[presetPreview.name].labelKey)
                : presetPreview.name,
            })}
          </div>
          {presetPreview.changes.length === 0 ? (
            <p className="config-hint">{t('config.presetNoChanges')}</p>
          ) : (
            <ul className="preset-preview-list">
              {presetPreview.changes.map(c => (
                <li key={c.key}>
                  {c.key}: {String(c.from ?? '—')} → {String(c.to ?? '—')}
                </li>
              ))}
            </ul>
          )}
          <div className="detail-actions">
            <button
              type="button"
              className="config-btn"
              disabled={saving}
              onClick={() => applyPreset(presetPreview.name)}
            >
              {t('config.presetConfirmApply')}
            </button>
            <button type="button" className="detail-action-btn" onClick={() => setPresetPreview(null)}>
              {t('common.cancel')}
            </button>
          </div>
        </div>
      )}

      {msg && <div className="config-hint" style={{ marginTop: '0.5rem' }}>{msg}</div>}
    </div>
  )
}
