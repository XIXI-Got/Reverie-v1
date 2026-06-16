export type UiStyleId = string

export const UI_STYLE_STORAGE_KEY = 'reverie-ui-style'
/** 默认 UI 风格：Style 1（默认） */
export const DEFAULT_UI_STYLE: UiStyleId = '1'
/** 变更默认风格时递增，触发一次性迁移 */
const UI_STYLE_DEFAULT_REV = '1'
const UI_STYLE_DEFAULT_REV_KEY = 'reverie-ui-style-rev'

/** 单个风格的色盘预览；后续批量加色板时主要改 swatch / name */
export type UiStyleDefinition = {
  id: UiStyleId
  /** 下拉菜单里显示的名字（不含序号） */
  name: string
  /** 圆形色盘 CSS background（纯色或 gradient 均可） */
  swatch: string
  /** 色盘描边，可选 */
  swatchRing?: string
}

export const UI_STYLES: UiStyleDefinition[] = [
  {
    id: '1',
    name: '默认',
    swatch: 'linear-gradient(145deg, #2A1F18 0%, #C9A067 42%, #FFFAF1 100%)',
    swatchRing: 'rgba(201, 160, 103, 0.45)',
  },
  {
    id: '2',
    name: '极简',
    swatch: 'linear-gradient(145deg, #F8F9FA 0%, #E8EAFF 55%, #7A7AFF 100%)',
    swatchRing: 'rgba(122, 122, 255, 0.35)',
  },
  {
    id: '3',
    name: '玻璃',
    swatch: 'linear-gradient(145deg, #6366F1 0%, #A78BFA 45%, #EEF2F9 100%)',
    swatchRing: 'rgba(99, 102, 241, 0.4)',
  },
  {
    id: '4',
    name: '现代超现实',
    swatch: 'linear-gradient(145deg, #ECEEF3 0%, #3B82F6 28%, #1E293B 52%, #D4FF00 100%)',
    swatchRing: 'rgba(59, 130, 246, 0.45)',
  },
  {
    id: '5',
    name: '暗蓝',
    swatch: 'linear-gradient(145deg, #0A0F1E 0%, #3B82F6 42%, #8B5CF6 78%, rgba(255,255,255,0.15) 100%)',
    swatchRing: 'rgba(139, 92, 246, 0.4)',
  },
  {
    id: '6',
    name: '海盐焦糖',
    swatch: 'linear-gradient(180deg, #A3D1CC 0%, #EAFBFB 20%, #F7F7EA 40%, #FAEDCD 60%, #EEBF79 80%, #E9A254 100%)',
    swatchRing: 'rgba(163, 209, 204, 0.55)',
  },
  {
    id: '7',
    name: '樱粉',
    swatch: 'linear-gradient(145deg, #FFF0F5 0%, #F4A6C0 45%, #FF6FA5 78%, #6E3550 100%)',
    swatchRing: 'rgba(255, 111, 165, 0.45)',
  },
  {
    id: '8',
    name: '雾松',
    swatch: 'linear-gradient(145deg, #EEF3ED 0%, #6FAE8F 50%, #3F6B53 100%)',
    swatchRing: 'rgba(111, 174, 143, 0.45)',
  },
  {
    id: '9',
    name: '霓虹夜',
    swatch: 'linear-gradient(145deg, #0B0B14 0%, #FF2E97 42%, #19E3FF 100%)',
    swatchRing: 'rgba(255, 46, 151, 0.5)',
  },
]

const UI_STYLE_ID_SET = new Set(UI_STYLES.map(item => item.id))

export function isUiStyleId(value: string | null | undefined): value is UiStyleId {
  return Boolean(value && UI_STYLE_ID_SET.has(value))
}

export function getUiStyle(id: UiStyleId): UiStyleDefinition | undefined {
  return UI_STYLES.find(item => item.id === id)
}

/** 启动时调用：无偏好或默认版本变更时写入 Style 1 */
export function ensureDefaultUiStyle() {
  if (typeof window === 'undefined') return
  try {
    const rev = localStorage.getItem(UI_STYLE_DEFAULT_REV_KEY)
    if (rev !== UI_STYLE_DEFAULT_REV) {
      localStorage.setItem(UI_STYLE_STORAGE_KEY, DEFAULT_UI_STYLE)
      localStorage.setItem(UI_STYLE_DEFAULT_REV_KEY, UI_STYLE_DEFAULT_REV)
      document.documentElement.setAttribute('data-ui-style', DEFAULT_UI_STYLE)
      return
    }
    const saved = localStorage.getItem(UI_STYLE_STORAGE_KEY)
    if (!isUiStyleId(saved)) {
      localStorage.setItem(UI_STYLE_STORAGE_KEY, DEFAULT_UI_STYLE)
      document.documentElement.setAttribute('data-ui-style', DEFAULT_UI_STYLE)
    }
  } catch {
    /* ignore */
  }
}

export function getInitialUiStyle(): UiStyleId {
  if (typeof window === 'undefined') return DEFAULT_UI_STYLE
  const saved = localStorage.getItem(UI_STYLE_STORAGE_KEY)
  if (isUiStyleId(saved)) return saved
  return DEFAULT_UI_STYLE
}

export function applyUiStyle(id: UiStyleId) {
  if (!isUiStyleId(id)) return
  document.documentElement.setAttribute('data-ui-style', id)
  localStorage.setItem(UI_STYLE_STORAGE_KEY, id)
}
