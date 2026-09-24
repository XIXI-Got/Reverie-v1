export const DEEPSEEK_CONTEXT_WINDOW = 1_000_000

export type ContextUsage = {
  used: number
  limit: number
  pct?: number
}

export function contextWindowForModel(model: string | null | undefined): number {
  const name = (model || '').toLowerCase()
  if (name.includes('deepseek')) return DEEPSEEK_CONTEXT_WINDOW
  if (name === 'qwen38-local') return 8192
  return 32_768
}

export function estimateTokensApprox(text: string): number {
  if (!text) return 0
  const cjk = (text.match(/[\u4e00-\u9fff]/g) || []).length
  const words = (text.match(/[a-zA-Z]+/g) || []).length
  return Math.max(0, Math.floor(cjk * 1.5 + words * 1.3 + text.length * 0.05))
}

export function formatContextTokens(n: number): string {
  if (!Number.isFinite(n) || n < 0) return '—'
  if (n >= 1_000_000) {
    const m = n / 1_000_000
    return Number.isInteger(m) ? `${m}M` : `${m.toFixed(1)}M`
  }
  if (n >= 10_000) return `${Math.round(n / 1000)}k`
  if (n >= 1000) return `${(n / 1000).toFixed(1)}k`
  return String(Math.round(n))
}

export function contextPercent(used: number, limit: number): number {
  if (!limit || limit <= 0) return 0
  return Math.max(0, Math.min(100, (used / limit) * 100))
}

export function formatContextPercent(pct: number): string {
  if (pct < 0.1) return '<0.1%'
  if (pct < 10) return `${pct.toFixed(1)}%`
  return `${Math.round(pct)}%`
}
