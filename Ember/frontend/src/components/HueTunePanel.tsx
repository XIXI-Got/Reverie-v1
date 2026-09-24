import { useCallback, useEffect, useMemo, useState } from 'react'
import { RotateCcw } from 'lucide-react'
import { useT } from '../contexts/LanguageContext'
import {
  applyHueState,
  defaultHueState,
  HUE_SPECS,
  loadHueState,
  saveHueState,
  type HueState,
  type HueStyleId,
} from '../lib/hueTune'

type Props = {
  styleId: HueStyleId
}

export function HueTunePanel({ styleId }: Props) {
  const { t } = useT()
  const spec = HUE_SPECS[styleId]
  const defaults = useMemo(() => defaultHueState(styleId), [styleId])
  const [values, setValues] = useState<HueState>(() => loadHueState(styleId))

  useEffect(() => {
    setValues(loadHueState(styleId))
  }, [styleId])

  const commit = useCallback(
    (next: HueState) => {
      setValues(next)
      saveHueState(styleId, next)
      applyHueState(styleId, next)
    },
    [styleId],
  )

  return (
    <div className="theme-tune-panel hue-tune-panel" onClick={e => e.stopPropagation()}>
      {spec.sliders.map(slider => {
        const value = values[slider.key] ?? defaults[slider.key]
        const isDefault = value === defaults[slider.key]
        return (
          <div key={slider.key} className="hue-tune-row">
            <button
              type="button"
              className="hue-tune-reset"
              title={t('theme.hueReset')}
              aria-label={t('theme.hueReset')}
              disabled={isDefault}
              onClick={() => commit({ ...values, [slider.key]: defaults[slider.key] })}
            >
              <RotateCcw size={13} strokeWidth={2.2} />
            </button>
            <span className="hue-tune-label">{t(slider.labelKey)}</span>
            <input
              type="range"
              className="hue-tune-slider"
              min={0}
              max={359}
              step={1}
              value={value}
              aria-label={t(slider.labelKey)}
              aria-valuetext={`${value}°`}
              onChange={e => commit({ ...values, [slider.key]: parseInt(e.target.value, 10) })}
            />
            <span className="hue-tune-val">{value}°</span>
          </div>
        )
      })}
    </div>
  )
}
