import { useEffect, useRef, useState } from 'react'
import { Sun, Moon } from 'lucide-react'
import { useT } from '../contexts/LanguageContext'
import { ThemeTunePanel } from './ThemeTunePanel'
import { HueTunePanel } from './HueTunePanel'
import { isHueStyleId } from '../lib/hueTune'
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

type Theme = 'dusk' | 'dawn'

const STYLE_NAME_KEYS: Record<string, string> = {
  '1': 'uiStyle.default',
  '2': 'uiStyle.minimal',
  '3': 'uiStyle.glass',
  '4': 'uiStyle.surreal',
  '5': 'uiStyle.darkBlue',
  '6': 'uiStyle.saltCaramel',
}

function getInitialTheme(): Theme {
  if (typeof window === 'undefined') return 'dawn'
  const saved = localStorage.getItem('reverie-theme') as Theme | null
  if (saved === 'dusk' || saved === 'dawn') return saved
  return 'dawn'
}

function applyTheme(next: Theme) {
  if (next === 'dawn') {
    document.documentElement.setAttribute('data-theme', 'dawn')
  } else {
    document.documentElement.removeAttribute('data-theme')
  }
  localStorage.setItem('reverie-theme', next)
}

/** Merged appearance controls (#38): dusk/dawn + UI style + tune panel. */
export function AppearanceSettings({
  style,
  onStyleChange,
  inline = false,
}: {
  style: UiStyleId
  onStyleChange: (id: UiStyleId) => void
  inline?: boolean
}) {
  const { t } = useT()
  const [open, setOpen] = useState(false)
  const [theme, setTheme] = useState<Theme>(getInitialTheme)
  const [tune, setTune] = useState<ThemeTuneState>(() => ({ ...THEME_TUNE_DEFAULT }))
  const wrapRef = useRef<HTMLDivElement>(null)
  const current = getUiStyle(style)

  const styleName = (id: string) => {
    const key = STYLE_NAME_KEYS[id]
    return key ? t(key) : getUiStyle(id)?.name ?? id
  }

  useEffect(() => {
    applyTheme(getInitialTheme())
    applyUiStyle(style)
    initThemeTune(THEME_TUNE_DEFAULT)
  }, [style])

  useEffect(() => {
    if (!open) return
    const onPointerDown = (e: PointerEvent) => {
      if (!wrapRef.current?.contains(e.target as Node)) setOpen(false)
    }
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false)
    }
    window.addEventListener('pointerdown', onPointerDown)
    window.addEventListener('keydown', onKeyDown)
    return () => {
      window.removeEventListener('pointerdown', onPointerDown)
      window.removeEventListener('keydown', onKeyDown)
    }
  }, [open])

  function toggleTheme() {
    const next = theme === 'dusk' ? 'dawn' : 'dusk'
    setTheme(next)
    applyTheme(next)
  }

  function selectStyle(next: UiStyleId) {
    onStyleChange(next)
    applyUiStyle(next)
    refreshThemeTuneAfterStyleChange(tune)
  }

  const showTune = style === '1'
  const showHue = isHueStyleId(style)

  const swatchStyle = current
    ? {
        background: current.swatch,
        boxShadow: current.swatchRing ? `inset 0 0 0 1.5px ${current.swatchRing}` : undefined,
      }
    : undefined

  return (
    <div
      className={`appearance-settings${inline ? ' appearance-settings--inline' : ''}`}
      ref={wrapRef}
    >
      <button
        type="button"
        className="theme-toggle"
        title={theme === 'dusk' ? t('theme.switchToDawn') : t('theme.switchToDusk')}
        aria-label={t('theme.toggle')}
        onClick={toggleTheme}
      >
        {theme === 'dusk' ? <Sun className="w-5 h-5" /> : <Moon className="w-5 h-5" />}
      </button>
      <button
        type="button"
        className={`ui-style-toggle${open ? ' active' : ''}`}
        title={current ? t('uiStyle.styleCurrent', { name: styleName(current.id) }) : t('uiStyle.switchStyle')}
        aria-label={t('config.appearance')}
        aria-expanded={open}
        onClick={() => setOpen(o => !o)}
      >
        <span className="ui-style-toggle-swatch" style={swatchStyle} aria-hidden />
      </button>
      {open && (
        <div
          className={`ui-style-menu-wrap appearance-settings-menu${showTune || showHue ? ' ui-style-menu-wrap--with-panel' : ''}`}
        >
          <div className="ui-style-menu" role="listbox">
            <div className="ui-style-menu-title">{t('config.appearance')}</div>
            {UI_STYLES.map(item => (
              <button
                key={item.id}
                type="button"
                role="option"
                aria-selected={style === item.id}
                className={`ui-style-option${style === item.id ? ' active' : ''}`}
                onClick={() => selectStyle(item.id)}
              >
                <span
                  className="ui-style-swatch"
                  style={{
                    background: item.swatch,
                    boxShadow: item.swatchRing ? `inset 0 0 0 1.5px ${item.swatchRing}` : undefined,
                  }}
                  aria-hidden
                />
                <span className="ui-style-name">{styleName(item.id)}</span>
              </button>
            ))}
          </div>
          {showTune && <ThemeTunePanel tune={tune} onChange={setTune} />}
          {isHueStyleId(style) && <HueTunePanel styleId={style} />}
        </div>
      )}
    </div>
  )
}
