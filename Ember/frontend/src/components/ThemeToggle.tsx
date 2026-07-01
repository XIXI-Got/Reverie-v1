import { useEffect, useState } from 'react'
import { Sun, Moon } from 'lucide-react'
import { useT } from '../contexts/LanguageContext'

type Theme = 'dusk' | 'dawn'

function getInitialTheme(): Theme {
  if (typeof window === 'undefined') return 'dawn'
  const saved = localStorage.getItem('reverie-theme') as Theme | null
  if (saved === 'dusk' || saved === 'dawn') return saved
  return 'dawn'
}

export function ThemeToggle() {
  const { t } = useT()
  const [theme, setTheme] = useState<Theme>(getInitialTheme)

  useEffect(() => {
    applyTheme(getInitialTheme())
  }, [])

  function applyTheme(next: Theme) {
    setTheme(next)
    if (next === 'dawn') {
      document.documentElement.setAttribute('data-theme', 'dawn')
    } else {
      document.documentElement.removeAttribute('data-theme')
    }
    localStorage.setItem('reverie-theme', next)
  }

  const toggle = () => {
    applyTheme(theme === 'dusk' ? 'dawn' : 'dusk')
  }

  return (
    <button
      onClick={toggle}
      className="theme-toggle"
      title={theme === 'dusk' ? t('theme.switchToDawn') : t('theme.switchToDusk')}
      aria-label={t('theme.toggle')}
    >
      {theme === 'dusk' ? <Sun className="w-5 h-5" /> : <Moon className="w-5 h-5" />}
    </button>
  )
}
