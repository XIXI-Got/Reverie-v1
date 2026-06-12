import { useCallback, useEffect } from 'react'
import { useT } from '../contexts/LanguageContext'
import {
  applyThemeTune,
  captureThemeBase,
  clearThemeTuneInline,
  FONT_SIZE_SLIDER,
  THEME_TUNE_DEFAULT,
  type ThemeTuneState,
} from '../lib/themeTune'

type Props = {
  tune: ThemeTuneState
  onChange: (next: ThemeTuneState) => void
}

export function ThemeTunePanel({ tune, onChange }: Props) {
  const { t } = useT()

  useEffect(() => {
    captureThemeBase()
  }, [])

  const updateType = useCallback(
    (value: number) => {
      const next = { type: value }
      onChange(next)
      applyThemeTune(next)
    },
    [onChange],
  )

  const reset = useCallback(() => {
    onChange({ ...THEME_TUNE_DEFAULT })
    clearThemeTuneInline()
    captureThemeBase()
  }, [onChange])

  return (
    <div className="theme-tune-panel" onClick={e => e.stopPropagation()}>
      <div className="theme-tune-head">
        <span className="theme-tune-title">{t('theme.tuneTitle')}</span>
        <button type="button" className="theme-tune-reset" onClick={reset}>
          {t('common.reset')}
        </button>
      </div>
      <label className="theme-tune-row">
        <span className="theme-tune-label">{t('theme.fontSize')}</span>
        <input
          type="range"
          className="theme-tune-slider"
          min={FONT_SIZE_SLIDER.min}
          max={FONT_SIZE_SLIDER.max}
          step={FONT_SIZE_SLIDER.step}
          value={tune.type}
          onChange={e => updateType(parseFloat(e.target.value))}
        />
        <span className="theme-tune-val">{tune.type.toFixed(2)}</span>
      </label>
    </div>
  )
}
