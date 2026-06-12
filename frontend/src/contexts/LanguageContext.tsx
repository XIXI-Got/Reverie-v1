import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from 'react'
import {
  type Language,
  type TranslateParams,
  getInitialLanguage,
  setStoredLanguage,
  translate,
  formatDate as fmtDate,
  formatTime as fmtTime,
  formatNumber as fmtNumber,
} from '../lib/i18n'

interface LanguageContextValue {
  lang: Language
  setLang: (lang: Language) => void
  t: (key: string, params?: TranslateParams) => string
  formatDate: (date: Date | string | number, options?: Intl.DateTimeFormatOptions) => string
  formatTime: (date: Date | string | number, options?: Intl.DateTimeFormatOptions) => string
  formatNumber: (value: number, options?: Intl.NumberFormatOptions) => string
}

const LanguageContext = createContext<LanguageContextValue | null>(null)

export function LanguageProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState<Language>(getInitialLanguage)

  const setLang = useCallback((next: Language) => {
    setLangState(next)
    setStoredLanguage(next)
  }, [])

  const value = useMemo<LanguageContextValue>(() => ({
    lang,
    setLang,
    t: (key, params) => translate(lang, key, params),
    formatDate: (date, options) => fmtDate(lang, date, options),
    formatTime: (date, options) => fmtTime(lang, date, options),
    formatNumber: (value, options) => fmtNumber(lang, value, options),
  }), [lang, setLang])

  return (
    <LanguageContext.Provider value={value}>
      {children}
    </LanguageContext.Provider>
  )
}

export function useT(): LanguageContextValue {
  const ctx = useContext(LanguageContext)
  if (!ctx) {
    throw new Error('useT must be used within LanguageProvider')
  }
  return ctx
}
