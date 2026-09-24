/** Helpers for chronological chat thinking/tool traces. */
import type { ChatMessage, ChatToolAction, ChatTracePart } from '../lib/api'

export function appendThinkingPart(parts: ChatTracePart[], delta: string): ChatTracePart[] {
  const text = delta
  if (!text) return parts
  const next = [...parts]
  const last = next[next.length - 1]
  if (last?.type === 'thinking') {
    next[next.length - 1] = { type: 'thinking', content: last.content + text }
  } else {
    next.push({ type: 'thinking', content: text })
  }
  return next
}

export function upsertToolPart(
  parts: ChatTracePart[],
  tool: { name: string; result?: string; status?: 'running' | 'done' },
): ChatTracePart[] {
  const next = [...parts]
  if (tool.status === 'done') {
    for (let i = next.length - 1; i >= 0; i--) {
      const p = next[i]
      if (p.type === 'tool' && p.name === tool.name && p.status === 'running') {
        next[i] = {
          type: 'tool',
          name: tool.name,
          result: tool.result || p.result || '',
          status: 'done',
        }
        return next
      }
    }
  }
  next.push({
    type: 'tool',
    name: tool.name,
    result: tool.result || '',
    status: tool.status || (tool.result ? 'done' : 'running'),
  })
  return next
}

/** Prefer stored trace; otherwise thinking then tools (never after final answer). */
export function resolveMessageTrace(m: ChatMessage): ChatTracePart[] {
  if (m.trace?.length) return m.trace
  const parts: ChatTracePart[] = []
  if (m.thinking?.trim()) {
    parts.push({ type: 'thinking', content: m.thinking })
  }
  for (const tool of m.tool_actions || []) {
    parts.push({
      type: 'tool',
      name: tool.name,
      result: tool.result,
      status: tool.status || 'done',
    })
  }
  return parts
}

export function toolsFromTrace(parts: ChatTracePart[]): ChatToolAction[] {
  return parts
    .filter((p): p is Extract<ChatTracePart, { type: 'tool' }> => p.type === 'tool')
    .map(p => ({
      name: p.name,
      result: p.result || '',
      status: p.status || 'done',
    }))
}

export function thinkingFromTrace(parts: ChatTracePart[]): string {
  return parts
    .filter((p): p is Extract<ChatTracePart, { type: 'thinking' }> => p.type === 'thinking')
    .map(p => p.content)
    .join('\n\n')
    .trim()
}
