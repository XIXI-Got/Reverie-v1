import { useState } from 'react'
import { useT } from '../../contexts/LanguageContext'
import type { ChatToolAction, ChatTurnTiming } from '../../lib/api'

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
    </div>
  )
}
