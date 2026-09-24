import { useState } from 'react'
import { useT } from '../../contexts/LanguageContext'
import type { ChatToolAction, ChatTracePart, ChatTurnTiming } from '../../lib/api'
import {
  contextPercent,
  formatContextPercent,
  formatContextTokens,
} from '../../lib/contextMeter'
import { ChatMarkdown } from '../ChatMarkdown'

export type StreamToolCall = {
  name: string
  result?: string
  status?: 'running' | 'done'
}

function formatMs(ms: number | undefined): string {
  if (typeof ms !== 'number' || !Number.isFinite(ms) || ms < 0) return '—'
  if (ms < 1000) return `${Math.round(ms)}ms`
  return `${(ms / 1000).toFixed(1)}s`
}

export function ChatThinkingIndicator({ phase }: { phase: string | null }) {
  const { t } = useT()
  const label =
    phase === 'memory' ? t('chat.phaseMemory')
    : phase === 'tools' ? t('chat.phaseTools')
    : phase === 'llm' ? t('chat.phaseLlm')
    : t('chat.thinkingWait')
  return (
    <div className="chat-thinking-wait" aria-live="polite">
      <span className="chat-thinking-dots" aria-hidden>
        <i /><i /><i />
      </span>
      <span className="chat-thinking-wait-label">{label}</span>
    </div>
  )
}

export function ChatThinkingBlock({
  content,
  defaultOpen = false,
}: {
  content: string
  defaultOpen?: boolean
}) {
  const { t } = useT()
  const [open, setOpen] = useState(defaultOpen)
  const trimmed = content.trim()
  if (!trimmed) return null
  return (
    <div className={`chat-thinking${open ? ' open' : ''}`}>
      <button
        type="button"
        className="chat-thinking-toggle"
        aria-expanded={open}
        onClick={() => setOpen(o => !o)}
      >
        {t('chat.thinking')}
        <span className="chat-thinking-chevron" aria-hidden>{open ? '▾' : '▸'}</span>
      </button>
      {open && (
        <div className="chat-thinking-body">
          <ChatMarkdown content={trimmed} />
        </div>
      )}
    </div>
  )
}

/** Render chronological thinking ↔ tool steps (final answer stays outside). */
export function ChatTraceList({
  parts,
  thinkingDefaultOpen = false,
}: {
  parts: ChatTracePart[]
  thinkingDefaultOpen?: boolean
}) {
  if (!parts.length) return null
  return (
    <div className="chat-trace-list">
      {parts.map((part, i) => {
        if (part.type === 'thinking') {
          return (
            <ChatThinkingBlock
              key={`think-${i}`}
              content={part.content}
              defaultOpen={thinkingDefaultOpen}
            />
          )
        }
        return (
          <ChatToolCalls key={`tool-${i}-${part.name}`} tools={[part]} />
        )
      })}
    </div>
  )
}

export function ChatToolCalls({
  tools,
}: {
  tools: Array<StreamToolCall | ChatToolAction>
}) {
  const { t } = useT()
  if (!tools.length) return null
  return (
    <div className="chat-tool-list">
      {tools.map((tool, i) => (
        <ChatToolCallCard key={`${tool.name}-${i}`} tool={tool} t={t} />
      ))}
    </div>
  )
}

function ChatToolCallCard({
  tool,
  t,
}: {
  tool: StreamToolCall | ChatToolAction
  t: (key: string, params?: Record<string, string | number>) => string
}) {
  const [open, setOpen] = useState(false)
  const status = 'status' in tool ? tool.status : 'done'
  const running = status === 'running'
  const result = (tool.result || '').trim()
  return (
    <div className={`chat-tool-card${running ? ' running' : ''}${open ? ' open' : ''}`}>
      <button
        type="button"
        className="chat-tool-toggle"
        aria-expanded={open}
        disabled={running && !result}
        onClick={() => setOpen(o => !o)}
      >
        <span className="chat-tool-name">{tool.name}</span>
        <span className="chat-tool-status">
          {running ? t('chat.toolRunning') : t('chat.toolDone')}
        </span>
        {!running && <span className="chat-tool-chevron" aria-hidden>{open ? '▾' : '▸'}</span>}
      </button>
      {open && result && (
        <pre className="chat-tool-result">{result}</pre>
      )}
    </div>
  )
}

export function ChatTimingStrip({ timing }: { timing?: ChatTurnTiming | null }) {
  const { t } = useT()
  if (!timing) return null
  const parts: Array<{ key: string; label: string; ms?: number }> = [
    { key: 'memory', label: t('chat.timingMemory'), ms: timing.memory_ms },
    { key: 'tools', label: t('chat.timingTools'), ms: timing.tools_ms },
    { key: 'ttft', label: t('chat.timingTtft'), ms: timing.llm_first_token_ms },
    { key: 'llm', label: t('chat.timingLlm'), ms: timing.llm_ms },
    { key: 'live', label: t('chat.timingLive'), ms: timing.live_ms },
  ]
  const shown = parts.filter(p => typeof p.ms === 'number' && (p.key === 'memory' || p.key === 'ttft' || p.key === 'llm' || (p.ms ?? 0) > 20))
  if (!shown.length && !timing.total_ms) return null
  return (
    <div className="chat-timing-strip" title={t('chat.timingHint')}>
      {shown.map(p => (
        <span key={p.key} className="chat-timing-part">
          {p.label} {formatMs(p.ms)}
        </span>
      ))}
      {typeof timing.total_ms === 'number' && (
        <span className="chat-timing-part chat-timing-total">
          {t('chat.timingTotal')} {formatMs(timing.total_ms)}
        </span>
      )}
      {typeof timing.total_tokens === 'number' && timing.total_tokens > 0 && (
        <span className="chat-timing-part chat-timing-tokens">
          {t('chat.timingTokens', { n: timing.total_tokens })}
        </span>
      )}
    </div>
  )
}

export function ChatContextMeter({
  used,
  limit,
}: {
  used: number
  limit: number
}) {
  const { t } = useT()
  const pct = contextPercent(used, limit)
  const r = 7
  const c = 2 * Math.PI * r
  const dash = (pct / 100) * c
  const tone = pct >= 90 ? 'danger' : pct >= 70 ? 'warn' : 'ok'
  const title = t('chat.contextMeterHint', {
    used: formatContextTokens(used),
    limit: formatContextTokens(limit),
    pct: formatContextPercent(pct),
  })
  return (
    <span className={`chat-context-meter ${tone}`} title={title} aria-label={title}>
      <svg className="chat-context-ring" viewBox="0 0 18 18" width="16" height="16" aria-hidden>
        <circle className="chat-context-ring-track" cx="9" cy="9" r={r} />
        <circle
          className="chat-context-ring-fill"
          cx="9"
          cy="9"
          r={r}
          strokeDasharray={`${dash} ${c}`}
          transform="rotate(-90 9 9)"
        />
      </svg>
      <span className="chat-context-pct">{formatContextPercent(pct)}</span>
    </span>
  )
}
