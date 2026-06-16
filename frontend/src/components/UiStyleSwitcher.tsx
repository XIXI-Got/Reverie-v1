import { useEffect, useRef, useState } from 'react'
import { useT } from '../contexts/LanguageContext'
import { ThemeTunePanel } from './ThemeTunePanel'
import {
  applyUiStyle,
  getUiStyle,
  UI_STYLES,
  type UiStyleId,
} from '../lib/uiStyle'
import {
  initThemeTune,
  refreshThemeTuneAfterStyleChange,
  THEME_TUNE_DEFAULT,
  type ThemeTuneState,
} from '../lib/themeTune'

const STYLE_NAME_KEYS: Record<string, string> = {
  '1': 'uiStyle.default',
  '2': 'uiStyle.minimal',
  '3': 'uiStyle.glass',
  '4': 'uiStyle.surreal',
  '5': 'uiStyle.darkBlue',
  '6': 'uiStyle.saltCaramel',
  '7': 'uiStyle.cherryPink',
  '8': 'uiStyle.mistyPine',
  '9': 'uiStyle.neonNight',
}

export function UiStyleSwitcher({
  style,
  onStyleChange,
  menuInline = false,
}: {
  style: UiStyleId
  onStyleChange: (id: UiStyleId) => void
  /** Mobile hamburger menu: expand panel inline instead of absolute dropdown */
  menuInline?: boolean
}) {
  const { t } = useT()
  const [open, setOpen] = useState(false)
  const [tune, setTune] = useState<ThemeTuneState>(() => ({ ...THEME_TUNE_DEFAULT }))
  const wrapRef = useRef<HTMLDivElement>(null)
  const current = getUiStyle(style)

  const styleName = (id: string) => {
    const key = STYLE_NAME_KEYS[id]
    return key ? t(key) : getUiStyle(id)?.name ?? id
  }

  useEffect(() => {
    applyUiStyle(style)
  }, [style])

  useEffect(() => {
    initThemeTune(THEME_TUNE_DEFAULT)
  }, [])

  useEffect(() => {
    if (!open) return

    const onPointerDown = (e: PointerEvent) => {
      if (!wrapRef.current?.contains(e.target as Node)) setOpen(false)
    }
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false)
    }

    const timer = window.setTimeout(() => {
      window.addEventListener('pointerdown', onPointerDown)
      window.addEventListener('keydown', onKeyDown)
    }, 0)

    return () => {
      clearTimeout(timer)
      window.removeEventListener('pointerdown', onPointerDown)
      window.removeEventListener('keydown', onKeyDown)
    }
  }, [open])

  function select(next: UiStyleId) {
    onStyleChange(next)
    applyUiStyle(next)
    refreshThemeTuneAfterStyleChange(tune)
    setOpen(false)
  }

  const swatchStyle = current
    ? {
        background: current.swatch,
        boxShadow: current.swatchRing
          ? `inset 0 0 0 1.5px ${current.swatchRing}`
          : undefined,
      }
    : undefined

  const currentName = current ? styleName(current.id) : ''

  return (
    <div className={`ui-style-switcher${menuInline ? ' ui-style-switcher--inline' : ''}`} ref={wrapRef}>
      <button
        type="button"
        className={`ui-style-toggle${open ? ' active' : ''}`}
        title={current ? t('uiStyle.styleCurrent', { name: currentName }) : t('uiStyle.switchStyle')}
        aria-label={t('uiStyle.switchStyle')}
        aria-expanded={open}
        aria-haspopup="listbox"
        onClick={e => {
          e.stopPropagation()
          setOpen(o => !o)
        }}
      >
        <span className="ui-style-toggle-swatch" style={swatchStyle} aria-hidden />
      </button>
      {open && (
        <div className="ui-style-menu-wrap">
          <div className="ui-style-menu" role="listbox" aria-label={t('uiStyle.styleMenu')}>
            {UI_STYLES.map(item => {
              const name = styleName(item.id)
              return (
                <button
                  key={item.id}
                  type="button"
                  role="option"
                  aria-selected={style === item.id}
                  aria-label={t('uiStyle.styleOption', { name })}
                  className={`ui-style-option${style === item.id ? ' active' : ''}`}
                  onClick={() => select(item.id)}
                >
                  <span
                    className="ui-style-swatch"
                    style={{
                      background: item.swatch,
                      boxShadow: item.swatchRing
                        ? `inset 0 0 0 1.5px ${item.swatchRing}`
                        : undefined,
                    }}
                    aria-hidden
                  />
                  <span className="ui-style-name">{name}</span>
                </button>
              )
            })}
          </div>
          <ThemeTunePanel tune={tune} onChange={setTune} />
        </div>
      )}
    </div>
  )
}
