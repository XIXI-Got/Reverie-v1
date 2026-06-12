/** 字号微调 — 在当前 UI 风格基础上缩放 --fs-*；不持久化，刷新恢复默认 */

export type ThemeTuneState = { type: number }

export const THEME_TUNE_DEFAULT: ThemeTuneState = { type: 1 }

export const FONT_SIZE_SLIDER = {
  label: '字号',
  min: 0.85,
  max: 1.2,
  step: 0.05,
} as const

const FS_VARS = [
  '--fs-2xs',
  '--fs-xs',
  '--fs-sm',
  '--fs-base',
  '--fs-md',
  '--fs-lg',
  '--fs-xl',
  '--fs-2xl',
  '--fs-page',
  '--fs-stat',
  '--fs-stat-label',
  '--fs-stat-sub',
  '--fs-nav',
  '--fs-nav-brand',
] as const

const LEGACY_STORAGE_KEY = 'reverie-theme-tune'

let baseSnapshot: Record<string, string> = {}

function parsePx(value: string): number | null {
  const m = value.trim().match(/^([\d.]+)px$/)
  return m ? parseFloat(m[1]) : null
}

/** 清除旧版 localStorage（曾保存多滑杆） */
export function discardPersistedThemeTune() {
  if (typeof window === 'undefined') return
  try {
    localStorage.removeItem(LEGACY_STORAGE_KEY)
  } catch {
    /* ignore */
  }
}

export function captureThemeBase() {
  if (typeof window === 'undefined') return
  const cs = getComputedStyle(document.documentElement)
  const snap: Record<string, string> = {}
  for (const name of FS_VARS) {
    const val = cs.getPropertyValue(name).trim()
    if (val) snap[name] = val
  }
  baseSnapshot = snap
}

function scaledPx(base: string, mult: number): string | null {
  const px = parsePx(base)
  if (px == null) return null
  return `${Math.round(px * mult * 100) / 100}px`
}

export function applyThemeTune(state: ThemeTuneState) {
  if (typeof window === 'undefined') return
  const root = document.documentElement

  for (const v of FS_VARS) {
    const base = baseSnapshot[v]
    if (!base) continue
    const next = scaledPx(base, state.type)
    if (next) root.style.setProperty(v, next)
  }

  root.style.setProperty('--tune-type', String(state.type))
  root.dataset.themeTune = state.type === 1 ? 'off' : 'on'
}

export function clearThemeTuneInline() {
  if (typeof window === 'undefined') return
  const root = document.documentElement
  for (const v of FS_VARS) root.style.removeProperty(v)
  root.style.removeProperty('--tune-type')
  delete root.dataset.themeTune
}

export function refreshThemeTuneAfterStyleChange(state: ThemeTuneState) {
  clearThemeTuneInline()
  requestAnimationFrame(() => {
    captureThemeBase()
    if (state.type !== 1) applyThemeTune(state)
  })
}

export function initThemeTune(state: ThemeTuneState = THEME_TUNE_DEFAULT) {
  discardPersistedThemeTune()
  clearThemeTuneInline()
  requestAnimationFrame(() => {
    captureThemeBase()
    if (state.type !== 1) applyThemeTune(state)
  })
}
