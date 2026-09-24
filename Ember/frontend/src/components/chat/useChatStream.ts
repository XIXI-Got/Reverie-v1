import { useRef, useCallback } from 'react'
import {
  api,
  type ChatAttachment,
  type ChatMessage,
  type ChatSettings,
  type ChatTokenUsage,
  type ChatTracePart,
  type ChatTurnTiming,
  type ConflictReportEntry,
  type MemoryRef,
  type PersonaInjectionDebug,
} from '../../lib/api'
import { toast } from 'sonner'
import {
  appendThinkingPart,
  thinkingFromTrace,
  toolsFromTrace,
  upsertToolPart,
} from '../../lib/chatTrace'

function parseThinkingStream(raw: string): { thinking: string; content: string } {
  const thinking: string[] = []
  const re = /<(thinking|think)>([\s\S]*?)<\/\1>/gi
  let m: RegExpExecArray | null
  while ((m = re.exec(raw)) !== null) {
    thinking.push(m[2].trim())
  }
  const content = raw.replace(/<(thinking|think)>[\s\S]*?<\/\1>/gi, '').trim()
  return { thinking: thinking.join('\n\n'), content: content || raw }
}

export type ToolMarkupConfirm = {
  confirm_id: string
  message_id?: string
  tools: Array<{ name?: string; arguments?: Record<string, unknown>; summary?: string }>
  body_text?: string
  leftover?: string
}

export type StreamHandlers = {
  onReset: () => void
  onToken: (accumulated: string) => void
  /** delta is this event's chunk; accumulated is full reasoning so far */
  onReasoning: (delta: string, accumulated: string) => void
  onTool: (tool: { name: string; result: string; status?: 'running' | 'done' }) => void
  onMemory: (items: MemoryRef[]) => void
  onPersona: (injection: PersonaInjectionDebug) => void
  onConflict?: (conflicts: ConflictReportEntry[] | undefined) => void
  onStatus?: (phase: string) => void
  onTiming?: (timing: ChatTurnTiming) => void
  onContext?: (usage: { used: number; limit: number; pct?: number }) => void
  onToolMarkupConfirm?: (payload: ToolMarkupConfirm) => void
}

export type UseChatStreamOptions = {
  settings: ChatSettings
  seedPhaseActive: boolean
  ensureConversationId: () => Promise<string>
  onUserMessage: (msg: ChatMessage) => void
  onAssistantMessage: (msg: ChatMessage) => void
  onReloadList: () => void
  onReloadConversation: (id: string) => void
  onStreamSettled?: (id: string) => void
  onError: (message: string) => void
  onStreamingChange: (streaming: boolean) => void
  onTurnMeta?: (meta: { model?: string; usage?: ChatTokenUsage | null }) => void
  streamHandlers: StreamHandlers
  t: (key: string, params?: Record<string, string | number>) => string
}

export function useChatStream({
  settings,
  seedPhaseActive,
  ensureConversationId,
  onUserMessage,
  onAssistantMessage,
  onReloadList,
  onReloadConversation,
  onStreamSettled,
  onError,
  onStreamingChange,
  onTurnMeta,
  streamHandlers,
  t,
}: UseChatStreamOptions) {
  const memoryRefsRef = useRef<MemoryRef[]>([])
  const conflictRef = useRef<ConflictReportEntry[]>([])
  const abortRef = useRef<AbortController | null>(null)
  const sendingRef = useRef(false)
  const streamingRef = useRef(false)

  const cancelStream = useCallback(() => {
    abortRef.current?.abort()
    abortRef.current = null
    streamingRef.current = false
    onStreamingChange(false)
    streamHandlers.onReset()
  }, [onStreamingChange, streamHandlers])

  const send = useCallback(async (
    text: string,
    attachments: ChatAttachment[],
    attachIds: string[],
  ) => {
    if ((!text && attachIds.length === 0) || streamingRef.current || sendingRef.current) return
    sendingRef.current = true
    onError('')

    const userMsg: ChatMessage = {
      id: `local-${Date.now()}`,
      role: 'user',
      content: text || (attachments.length ? t('chat.attachmentCount', { n: attachments.length }) : ''),
      attachments: attachments.length ? attachments : undefined,
      created_at: new Date().toISOString(),
    }
    onUserMessage(userMsg)
    streamingRef.current = true
    onStreamingChange(true)
    streamHandlers.onReset()
    memoryRefsRef.current = []
    conflictRef.current = []

    api.tick(1).catch(e => {
      toast.error(e instanceof Error ? e.message : t('common.operationFailed'))
    })

    const convId = await ensureConversationId()
    const ac = new AbortController()
    abortRef.current = ac
    let accumulated = ''
    let reasoningAccum = ''
    let streamTrace: ChatTracePart[] = []
    let streamCompleted = false

    try {
      await api.sendMessageStream(convId, text, settings, ev => {
        if (ev.type === 'warn' && ev.message) {
          onError(ev.message)
        } else if (ev.type === 'persona' && ev.injection) {
          streamHandlers.onPersona(ev.injection)
        } else if (ev.type === 'memory' && ev.items && !seedPhaseActive) {
          memoryRefsRef.current = ev.items
          streamHandlers.onMemory(ev.items)
        } else if (ev.type === 'status' && ev.phase) {
          streamHandlers.onStatus?.(ev.phase)
        } else if (ev.type === 'context' && typeof ev.used === 'number' && typeof ev.limit === 'number') {
          streamHandlers.onContext?.({ used: ev.used, limit: ev.limit, pct: ev.pct })
        } else if (ev.type === 'tool' && ev.name) {
          const tool = {
            name: ev.name,
            result: ev.result || '',
            status: ev.status || (ev.result ? 'done' as const : 'running' as const),
          }
          streamTrace = upsertToolPart(streamTrace, tool)
          streamHandlers.onTool(tool)
        } else if (ev.type === 'reasoning' && ev.content) {
          reasoningAccum += ev.content
          streamTrace = appendThinkingPart(streamTrace, ev.content)
          streamHandlers.onReasoning(ev.content, reasoningAccum)
        } else if (ev.type === 'conflict' && ev.conflicts?.length) {
          conflictRef.current = ev.conflicts
          streamHandlers.onConflict?.(ev.conflicts)
        } else if (ev.type === 'tool_markup_confirm' && ev.confirm_id) {
          streamHandlers.onToolMarkupConfirm?.({
            confirm_id: ev.confirm_id,
            message_id: ev.message_id,
            tools: ev.tools || [],
            body_text: ev.body_text,
            leftover: ev.leftover,
          })
        } else if (ev.type === 'token' && ev.content) {
          accumulated += ev.content
          streamHandlers.onToken(accumulated)
        } else if (ev.type === 'done') {
          streamCompleted = true
          const refs = memoryRefsRef.current
          const tagParsed = parseThinkingStream(accumulated)
          const serverTrace = ev.trace?.length ? ev.trace : undefined
          const localTrace = streamTrace.length ? streamTrace : undefined
          const trace = serverTrace || localTrace
          const thinking = ev.thinking
            || thinkingFromTrace(trace || [])
            || reasoningAccum
            || tagParsed.thinking
            || undefined
          const visible = (ev.content ?? '').trim()
            || tagParsed.content.trim()
            || accumulated.trim()
          const conflicts = conflictRef.current.length ? [...conflictRef.current] : undefined
          const hasConflict = conflictRef.current.length > 0
          conflictRef.current = []
          streamHandlers.onConflict?.(undefined)
          onReloadList()
          if (!visible && !thinking && !ev.message_id) {
            void onReloadConversation(convId)
            return
          }
          const toolActions = ev.tool_actions?.length
            ? ev.tool_actions
            : (trace ? toolsFromTrace(trace) : undefined)
          const assistant: ChatMessage = {
            id: ev.message_id || `asst-${Date.now()}`,
            role: 'assistant',
            content: visible,
            thinking: thinking || undefined,
            trace: trace || undefined,
            memory_refs: refs.length ? refs : undefined,
            tool_actions: toolActions,
            conflict_hint: hasConflict ? true : undefined,
            conflicts,
            timing: ev.timing,
            created_at: new Date().toISOString(),
          }
          onAssistantMessage(assistant)
          onTurnMeta?.({ model: ev.model, usage: ev.usage })
          if (ev.timing) streamHandlers.onTiming?.(ev.timing)
          if (ev.context && typeof ev.context.used === 'number' && typeof ev.context.limit === 'number') {
            streamHandlers.onContext?.(ev.context)
          }
          streamingRef.current = false
          onStreamingChange(false)
          streamHandlers.onReset()
          // Do not GET-replace messages here: a stale snapshot drops the reply
          // (assistant id is a server uuid, not local-/asst-).
        } else if (ev.type === 'error') {
          onError(ev.error || t('chat.sendFailed'))
          void onReloadConversation(convId)
        }
      }, ac.signal, attachIds)
    } catch (e: unknown) {
      if (e instanceof Error && e.name === 'AbortError') {
        onError(t('chat.sendCancelled'))
      } else {
        onError(e instanceof Error ? e.message : t('chat.sendFailed'))
      }
    } finally {
      abortRef.current = null
      sendingRef.current = false
      streamingRef.current = false
      onStreamingChange(false)
      if (!streamCompleted) {
        const leftover = accumulated.trim()
        const leftoverThink = reasoningAccum.trim()
        if (leftover || leftoverThink || streamTrace.length) {
          onAssistantMessage({
            id: `asst-${Date.now()}`,
            role: 'assistant',
            content: leftover,
            thinking: leftoverThink || thinkingFromTrace(streamTrace) || undefined,
            trace: streamTrace.length ? streamTrace : undefined,
            tool_actions: streamTrace.length ? toolsFromTrace(streamTrace) : undefined,
            created_at: new Date().toISOString(),
          })
        }
        streamHandlers.onReset()
        void onReloadConversation(convId)
      } else {
        onStreamSettled?.(convId)
      }
    }
  }, [
    settings,
    seedPhaseActive,
    ensureConversationId,
    onUserMessage,
    onAssistantMessage,
    onReloadList,
    onReloadConversation,
    onStreamSettled,
    onError,
    onStreamingChange,
    onTurnMeta,
    streamHandlers,
    t,
  ])

  return { send, cancelStream }
}

export { parseThinkingStream }
