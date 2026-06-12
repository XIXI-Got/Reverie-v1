import { zh } from '../locales/zh'
import { en } from '../locales/en'
import type { Messages } from '../locales/types'

export type Language = 'zh' | 'en'

export const LANG_STORAGE_KEY = 'reverie-lang'
export const DEFAULT_LANGUAGE: Language = 'zh'

const dictionaries: Record<Language, Messages> = { zh, en }

export function getInitialLanguage(): Language {
  if (typeof window === 'undefined') return DEFAULT_LANGUAGE
  const saved = localStorage.getItem(LANG_STORAGE_KEY)
  if (saved === 'zh' || saved === 'en') return saved
  return DEFAULT_LANGUAGE
}

export function setStoredLanguage(lang: Language): void {
  localStorage.setItem(LANG_STORAGE_KEY, lang)
}

type DictValue = string | Record<string, unknown>

function resolveKey(dict: DictValue, key: string): string | undefined {
  const parts = key.split('.')
  let cur: DictValue | undefined = dict
  for (const part of parts) {
    if (cur == null || typeof cur !== 'object') return undefined
    cur = (cur as Record<string, DictValue>)[part]
  }
  return typeof cur === 'string' ? cur : undefined
}

export type TranslateParams = Record<string, string | number>

function interpolate(template: string, params?: TranslateParams): string {
  if (!params) return template
  return template.replace(/\{(\w+)\}/g, (_, name: string) => {
    const val = params[name]
    return val !== undefined ? String(val) : `{${name}}`
  })
}

export function translate(
  lang: Language,
  key: string,
  params?: TranslateParams,
): string {
  const primary = resolveKey(dictionaries[lang], key)
  if (primary !== undefined) return interpolate(primary, params)

  const fallback = resolveKey(dictionaries.zh, key)
  if (fallback !== undefined) return interpolate(fallback, params)

  const zhDirect = resolveKey(zh, key)
  if (zhDirect !== undefined) return interpolate(zhDirect, params)

  return key
}

export function formatDate(
  lang: Language,
  date: Date | string | number,
  options?: Intl.DateTimeFormatOptions,
): string {
  const d = date instanceof Date ? date : new Date(date)
  const locale = lang === 'zh' ? 'zh-CN' : 'en-US'
  return d.toLocaleDateString(locale, options)
}

export function formatTime(
  lang: Language,
  date: Date | string | number,
  options?: Intl.DateTimeFormatOptions,
): string {
  const d = date instanceof Date ? date : new Date(date)
  const locale = lang === 'zh' ? 'zh-CN' : 'en-US'
  return d.toLocaleTimeString(locale, { hour: '2-digit', minute: '2-digit', hour12: false, ...options })
}

export function formatNumber(
  lang: Language,
  value: number,
  options?: Intl.NumberFormatOptions,
): string {
  const locale = lang === 'zh' ? 'zh-CN' : 'en-US'
  return value.toLocaleString(locale, options)
}
