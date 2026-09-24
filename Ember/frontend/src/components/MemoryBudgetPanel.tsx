import { useEffect, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { api, type ContextBudgetSettings } from '../lib/api'
import { useT } from '../contexts/LanguageContext'

export function MemoryBudgetPanel() {
  const { t } = useT()
  const queryClient = useQueryClient()
  const [settings, setSettings] = useState<ContextBudgetSettings | null>(null)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [msg, setMsg] = useState('')

  async function load() {
    setLoading(true)
    try {
      const data = await api.getContextBudgetSettings()
      setSettings(data)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    load()
  }, [])

  async function savePatch(patch: Partial<ContextBudgetSettings>) {
    if (!settings) return
    setSaving(true)
    setMsg('')
    try {
      const next = await api.patchContextBudgetSettings(patch)
      setSettings(next)
      setMsg(t('config.configSaved'))
      await queryClient.invalidateQueries({ queryKey: ['context-budget'] })
    } catch (e: unknown) {
      setMsg(e instanceof Error ? e.message : t('common.saveFailed'))
    } finally {
      setSaving(false)
    }
  }

  if (loading || !settings) {
    return <div className="loading-text">{t('common.loading')}</div>
  }

  const memorySharePct = Math.round(settings.memory_share * 10) * 10
  const approxTokens = settings.memory_budget_resolved
  const softCap = settings.memory_budget_soft_cap ?? Math.round(approxTokens * 1.05)

  return (
    <div className="memory-budget-panel" id="memory-budget-panel">
      <div className="config-grid">
        <div className="config-cell">
          <div className="config-cell-lbl">{t('config.budgetMinScore')}</div>
          <div className="config-cell-val">{settings.min_retrieval_score.toFixed(2)}</div>
        </div>
        <div className="config-cell">
          <div className="config-cell-lbl">{t('config.budgetMaxPerMessage')}</div>
          <div className="config-cell-val">{settings.max_per_message}</div>
        </div>
        <div className="config-cell">
          <div className="config-cell-lbl">{t('config.budgetSurfaceMaxItems')}</div>
          <div className="config-cell-val">{settings.surface_max_items}</div>
        </div>
        <div className="config-cell">
          <div className="config-cell-lbl">{t('config.budgetApproxTokens')}</div>
          <div className="config-cell-val">≈ {approxTokens}</div>
        </div>
      </div>

      <p className="config-hint">{t('config.decayExplainHint')}</p>

      <label className="theme-tune-row" style={{ marginTop: '1rem' }}>
        <span className="theme-tune-label">{t('config.budgetMemorySharePct')}</span>
        <input
          type="range"
          min={0.1}
          max={0.8}
          step={0.1}
          value={settings.memory_share}
          disabled={saving}
          onChange={e => {
            const snapped = Math.round(parseFloat(e.target.value) * 10) / 10
            setSettings({ ...settings, memory_share: snapped })
          }}
          onMouseUp={() => savePatch({ memory_share: Math.round(settings.memory_share * 10) / 10 })}
          onTouchEnd={() => savePatch({ memory_share: Math.round(settings.memory_share * 10) / 10 })}
        />
        <span className="theme-tune-val">{memorySharePct}%</span>
      </label>
      <p className="config-hint">{t('config.budgetShareHelper', { pct: memorySharePct, tokens: approxTokens })}</p>
      <p className="config-hint">{t('config.budgetSoftCapHint', { soft: softCap, nominal: approxTokens })}</p>

      <label className="theme-tune-row">
        <span className="theme-tune-label">{t('config.budgetSurfaceTier')}</span>
        <input
          type="range"
          min={0}
          max={1}
          step={0.05}
          value={settings.surface_tier}
          disabled={saving}
          onChange={e => setSettings({ ...settings, surface_tier: parseFloat(e.target.value) })}
          onMouseUp={() => savePatch({ surface_tier: settings.surface_tier })}
          onTouchEnd={() => savePatch({ surface_tier: settings.surface_tier })}
        />
        <span className="theme-tune-val">{settings.surface_tier.toFixed(2)}</span>
      </label>

      <label className="theme-tune-row">
        <span className="theme-tune-label">{t('config.budgetCompressStrength')}</span>
        <input
          type="range"
          min={0.1}
          max={1}
          step={0.05}
          value={settings.compress_strength}
          disabled={saving}
          onChange={e => setSettings({ ...settings, compress_strength: parseFloat(e.target.value) })}
          onMouseUp={() => savePatch({ compress_strength: settings.compress_strength })}
          onTouchEnd={() => savePatch({ compress_strength: settings.compress_strength })}
        />
        <span className="theme-tune-val">{settings.compress_strength.toFixed(2)}</span>
      </label>

      <label className="theme-tune-row">
        <span className="theme-tune-label">{t('config.budgetSurfaceMaxItems')}</span>
        <input
          type="range"
          min={1}
          max={12}
          step={1}
          value={settings.surface_max_items}
          disabled={saving}
          onChange={e => setSettings({ ...settings, surface_max_items: parseInt(e.target.value, 10) })}
          onMouseUp={() => savePatch({ surface_max_items: settings.surface_max_items })}
          onTouchEnd={() => savePatch({ surface_max_items: settings.surface_max_items })}
        />
        <span className="theme-tune-val">{settings.surface_max_items}</span>
      </label>
      <p className="config-hint">{t('config.budgetSurfaceMaxHint')}</p>

      {msg && <div className="config-hint" style={{ marginTop: '0.5rem' }}>{msg}</div>}
    </div>
  )
}
