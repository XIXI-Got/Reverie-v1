/** HSB 色调微调 — 玻璃 1 条、海盐焦糖 2 条（对比色端）；持久化 */

export type HueStyleId = '3' | '6'

export type HueState = Record<string, number>

type HueColor = { prop: string; hex: string }

type HueSliderSpec = {
  key: string
  labelKey: string
  /** 参考色，滑杆显示该色的 H */
  refHex: string
  colors: HueColor[]
}

type HueStyleSpec = {
  sliders: HueSliderSpec[]
  /** 玻璃 mesh 用的 hue-rotate */
  mesh?: boolean
}

const STORAGE_KEY = 'reverie-hue-tune'

function clamp(n: number, min: number, max: number) {
  return Math.min(max, Math.max(min, n))
}

export function hexToRgb(hex: string): [number, number, number] {
  const raw = hex.replace('#', '')
  const n = raw.length === 3 ? raw.split('').map(c => c + c).join('') : raw
  const v = parseInt(n, 16)
  return [(v >> 16) & 255, (v >> 8) & 255, v & 255]
}

function rgbToHex(r: number, g: number, b: number): string {
  const to = (x: number) => clamp(Math.round(x), 0, 255).toString(16).padStart(2, '0')
  return `#${to(r)}${to(g)}${to(b)}`.toUpperCase()
}

export function rgbToHsb(r: number, g: number, b: number): { h: number; s: number; b: number } {
  const R = r / 255
  const G = g / 255
  const B = b / 255
  const max = Math.max(R, G, B)
  const min = Math.min(R, G, B)
  const d = max - min
  let h = 0
  if (d !== 0) {
    if (max === R) h = ((G - B) / d) % 6
    else if (max === G) h = (B - R) / d + 2
    else h = (R - G) / d + 4
    h *= 60
    if (h < 0) h += 360
  }
  const s = max === 0 ? 0 : d / max
  return { h, s: s * 100, b: max * 100 }
}

export function hsbToRgb(h: number, s: number, b: number): [number, number, number] {
  const S = s / 100
  const V = b / 100
  const C = V * S
  const X = C * (1 - Math.abs(((h / 60) % 2) - 1))
  const m = V - C
  let rp = 0
  let gp = 0
  let bp = 0
  const hi = Math.floor(((h % 360) + 360) % 360 / 60)
  switch (hi) {
    case 0: rp = C; gp = X; break
    case 1: rp = X; gp = C; break
    case 2: gp = C; bp = X; break
    case 3: gp = X; bp = C; break
    case 4: rp = X; bp = C; break
    default: rp = C; bp = X; break
  }
  return [(rp + m) * 255, (gp + m) * 255, (bp + m) * 255]
}

export function hexToHsb(hex: string) {
  const [r, g, b] = hexToRgb(hex)
  return rgbToHsb(r, g, b)
}

export function roundHue(h: number): number {
  const n = Math.round(h) % 360
  return n < 0 ? n + 360 : n
}

export function shiftHexHue(hex: string, delta: number): string {
  if (!delta) return hex
  const { h, s, b } = hexToHsb(hex)
  const next = ((h + delta) % 360 + 360) % 360
  const [r, g, bl] = hsbToRgb(next, s, b)
  return rgbToHex(r, g, bl)
}

function hueOf(hex: string): number {
  return roundHue(hexToHsb(hex).h)
}

function rgbTriplet(hex: string): string {
  return hexToRgb(hex).join(', ')
}

const GLASS_ACCENT = '#6366F1'

export const HUE_SPECS: Record<HueStyleId, HueStyleSpec> = {
  '3': {
    mesh: true,
    sliders: [
      {
        key: 'h',
        labelKey: 'theme.hue',
        refHex: GLASS_ACCENT,
        colors: [
          { prop: '--color-accent', hex: GLASS_ACCENT },
          { prop: '--color-accent-lt', hex: '#818CF8' },
          { prop: '--network-node-dynamic', hex: '#4A8CFF' },
          { prop: '--network-node-permanent', hex: '#8B5CF6' },
          { prop: '--network-node-feel', hex: '#C4B5FD' },
          { prop: '--network-node-chain', hex: '#5EC4D4' },
          { prop: '--ui3-hero-1', hex: '#2F4768' },
          { prop: '--ui3-hero-2', hex: '#3B5085' },
          { prop: '--ui3-hero-3', hex: '#4E4375' },
          { prop: '--ui3-hero-4', hex: '#5D4588' },
        ],
      },
    ],
  },
  '6': {
    sliders: [
      {
        key: 'cool',
        labelKey: 'theme.hueSalt',
        refHex: '#A3D1CC',
        colors: [
          { prop: '--ui6-blue', hex: '#A3D1CC' },
          { prop: '--ui6-light-blue', hex: '#EAFBFB' },
          { prop: '--ui6-ink', hex: '#2E685F' },
          { prop: '--text-muted', hex: '#5A9E97' },
          { prop: '--text-ghost', hex: '#8BBAB4' },
          { prop: '--ui6-sc-mint', hex: '#B0E3DC' },
          { prop: '--ui6-sc-cyan', hex: '#A0ECE9' },
        ],
      },
      {
        key: 'warm',
        labelKey: 'theme.hueCaramel',
        refHex: '#E9A254',
        colors: [
          { prop: '--ui6-orange-deep', hex: '#E9A254' },
          { prop: '--ui6-orange', hex: '#EEBF79' },
          { prop: '--ui6-light-orange', hex: '#FAEDCD' },
          { prop: '--ui6-cream', hex: '#F7F7EA' },
          { prop: '--ui6-sc-yellow', hex: '#F8EE81' },
          { prop: '--ui6-sc-cream-yellow', hex: '#FCF7AE' },
          { prop: '--ui6-sc-cream', hex: '#FCFBDA' },
          { prop: '--ui6-hero', hex: '#FFC862' },
          { prop: '--network-node-chain', hex: '#FFD700' },
        ],
      },
    ],
  },
}

const RGB_FROM_HEX: Record<string, string> = {
  '--color-accent': '--ink-rgb',
  '--ui6-blue': '--ui6-blue-rgb',
  '--ui6-ink': '--ui6-ink-rgb',
  '--ui6-light-blue': '--ui6-light-blue-rgb',
  '--ui6-orange-deep': '--ui6-orange-deep-rgb',
  '--ui6-cream': '--ui6-cream-rgb',
  '--ui6-light-orange': '--ui6-light-orange-rgb',
}

const INLINE_PROPS = [
  '--hue-shift',
  '--ink-rgb',
  '--ui6-blue-rgb',
  '--ui6-ink-rgb',
  '--ui6-light-blue-rgb',
  '--ui6-orange-deep-rgb',
  '--ui6-cream-rgb',
  '--ui6-light-orange-rgb',
  ...new Set(
    Object.values(HUE_SPECS).flatMap(spec =>
      spec.sliders.flatMap(s => s.colors.map(c => c.prop)),
    ),
  ),
]

export function isHueStyleId(id: string | null | undefined): id is HueStyleId {
  return id === '3' || id === '6'
}

export function defaultHueState(styleId: HueStyleId): HueState {
  const out: HueState = {}
  for (const slider of HUE_SPECS[styleId].sliders) {
    out[slider.key] = hueOf(slider.refHex)
  }
  return out
}

function isDefaultState(styleId: HueStyleId, state: HueState): boolean {
  const defaults = defaultHueState(styleId)
  return HUE_SPECS[styleId].sliders.every(s => (state[s.key] ?? defaults[s.key]) === defaults[s.key])
}

function readStore(): Partial<Record<HueStyleId, HueState>> {
  if (typeof window === 'undefined') return {}
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return {}
    const parsed = JSON.parse(raw) as unknown
    if (!parsed || typeof parsed !== 'object') return {}
    return parsed as Partial<Record<HueStyleId, HueState>>
  } catch {
    return {}
  }
}

function writeStore(all: Partial<Record<HueStyleId, HueState>>) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(all))
  } catch {
    /* ignore */
  }
}

export function loadHueState(styleId: HueStyleId): HueState {
  const defaults = defaultHueState(styleId)
  const saved = readStore()[styleId]
  if (!saved) return defaults
  const next = { ...defaults }
  for (const slider of HUE_SPECS[styleId].sliders) {
    const v = saved[slider.key]
    if (typeof v === 'number' && Number.isFinite(v)) {
      next[slider.key] = clamp(roundHue(v), 0, 359)
    }
  }
  return next
}

export function saveHueState(styleId: HueStyleId, state: HueState) {
  const all = readStore()
  if (isDefaultState(styleId, state)) delete all[styleId]
  else all[styleId] = state
  writeStore(all)
}

export function clearHueTuneInline() {
  if (typeof window === 'undefined') return
  const root = document.documentElement
  for (const prop of INLINE_PROPS) root.style.removeProperty(prop)
}

function applyState(styleId: HueStyleId, state: HueState) {
  const root = document.documentElement
  const spec = HUE_SPECS[styleId]
  const defaults = defaultHueState(styleId)

  if (spec.mesh) {
    const slider = spec.sliders[0]
    const delta = (state[slider.key] ?? defaults[slider.key]) - defaults[slider.key]
    root.style.setProperty('--hue-shift', `${delta}deg`)
  }

  for (const slider of spec.sliders) {
    const delta = (state[slider.key] ?? defaults[slider.key]) - defaults[slider.key]
    for (const color of slider.colors) {
      const hex = shiftHexHue(color.hex, delta)
      root.style.setProperty(color.prop, hex)
      const rgbProp = RGB_FROM_HEX[color.prop]
      if (rgbProp) root.style.setProperty(rgbProp, rgbTriplet(hex))
    }
  }
}

export function applyHueState(styleId: HueStyleId, state: HueState) {
  if (typeof window === 'undefined') return
  clearHueTuneInline()
  if (isDefaultState(styleId, state)) return
  applyState(styleId, state)
}

/** 按当前 UI 风格恢复或清除色调 */
export function applyHueTuneForStyle(styleId: string) {
  if (typeof window === 'undefined') return
  if (!isHueStyleId(styleId)) {
    clearHueTuneInline()
    return
  }
  applyHueState(styleId, loadHueState(styleId))
}
