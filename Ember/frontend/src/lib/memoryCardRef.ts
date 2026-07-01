import type { MemoryRef } from './api'

/** 从浮现 ref.id 解析 v3 记忆卡 id（resume:xxx / card:xxx:… / persist:xxx） */
export function parseCardIdFromMemoryRef(ref: MemoryRef): string | null {
  const raw = (ref.id || '').trim()
  if (!raw) return null
  if (raw.startsWith('resume:')) return raw.slice('resume:'.length) || null
  if (raw.startsWith('card:')) {
    const parts = raw.split(':')
    return parts[1] || null
  }
  if (raw.startsWith('persist:')) {
    const cid = raw.slice('persist:'.length)
    if (cid && !cid.includes(':')) return cid
  }
  if (/^[a-f0-9]{12}$/i.test(raw)) return raw
  return null
}
