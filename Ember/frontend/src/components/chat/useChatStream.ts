import { useRef, useCallback } from 'react'
import {
  api,
  type ChatAttachment,
  type ChatMessage,
  type ChatSettings,
  type ChatTokenUsage,
  type ChatTurnTiming,
  type ConflictReportEntry,
  type MemoryRef,
  type PersonaInjectionDebug,
} from '../../lib/api'
import { toast } from 'sonner'

function parseThinkingStream(raw: string): { thinking: string; content: string } {
  const thinking: string[] = []
  const re = /<thinking>([\s\S]*?)<\/thinking>/gi
  let m: RegExpExecArray | null
  while ((m = re.exec(raw)) !== null) {
    thinking.push(m[1].trim())
  }
  const content = raw.replace(/<thinking>[\s\S]*?<\/thinking>/gi, '').trim()
  return { thinking: thinking.join('\n\n'), content: content || raw }
}

export type StreamHandlers = {
  onReset: () => void
  onToken: (accumulated: string) => void
  onReasoning: (accumulated: string) => void
  onTool: (tool: { name: string; result: string; status?: 'running' | 'done' }) => void
  onMemory: (items: MemoryRef[]) => void
  onPersona: (injection: PersonaInjectionDebug) => void
  onConflict?: (conflicts: ConflictReportEntry[] | undefined) => void
  onStatus?: (phase: string) => void
  onTiming?: (timing: ChatTurnTiming) => void
}

export type UseChatStreamOptions = {
  settings: ChatSettings
  seedPhaseActive: boolean
  ensureConversationId: () => Promise<string>
  onUserMessage: (msg: ChatMessage) => void
  onAssistantMessage: (msg: ChatMessage) => void
  onReloadList: () => void
  onReloadConversation: (id: string) => void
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
        } else if (ev.type === 'tool' && ev.name) {
          streamHandlers.onTool({
            name: ev.name,
            result: ev.result || '',
            status: ev.status || (ev.result ? 'done' : 'running'),
          })
        } else if (ev.type === 'reasoning' && ev.content) {
          reasoningAccum += ev.content
          streamHandlers.onReasoning(reasoningAccum)
        } else if (ev.type === 'conflict' && ev.conflicts?.length) {
          conflictRef.current = ev.conflicts
          streamHandlers.onConflict?.(ev.conflicts)
        } else if (ev.type === 'token' && ev.content) {
          accumulated += ev.content
          streamHandlers.onToken(accumulated)
        } else if (ev.type === 'done') {
          streamCompleted = true
          const refs = memoryRefsRef.current
          const tagParsed = parseThinkingStream(accumulated)
          const thinking = ev.thinking || reasoningAccum || tagParsed.thinking || undefined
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
          const assistant: ChatMessage = {
            id: ev.message_id || `asst-${Date.now()}`,
            role: 'assistant',
            content: visible,
            thinking: thinking || undefined,
            memory_refs: refs.length ? refs : undefined,
            tool_actions: ev.tool_actions?.length ? ev.tool_actions : undefined,
            conflict_hint: hasConflict ? true : undefined,
            conflicts,
            timing: ev.timing,
            created_at: new Date().toISOString(),
          }
          onAssistantMessage(assistant)
          onTurnMeta?.({ model: ev.model, usage: ev.usage })
          if (ev.timing) streamHandlers.onTiming?.(ev.timing)
          streamingRef.current = false
          onStreamingChange(false)
          streamHandlers.onReset()
          void onReloadConversation(convId)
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
        streamHandlers.onReset()
        void onReloadConversation(convId)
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
    onError,
    onStreamingChange,
    onTurnMeta,
    streamHandlers,
    t,
  ])

  return { send, cancelStream }
}

export { parseThinkingStream }
