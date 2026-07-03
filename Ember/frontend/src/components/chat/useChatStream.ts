import { useRef, useCallback } from 'react'
import {
  api,
  type ChatAttachment,
  type ChatMessage,
  type ChatSettings,
  type MemoryRef,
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
  onTool: (tool: { name: string; result: string }) => void
  onMemory: (items: MemoryRef[]) => void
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
  streamHandlers,
  t,
}: UseChatStreamOptions) {
  const memoryRefsRef = useRef<MemoryRef[]>([])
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

    api.tick(1).catch(e => {
      toast.error(e instanceof Error ? e.message : t('common.operationFailed'))
    })

    const convId = await ensureConversationId()
    const ac = new AbortController()
    abortRef.current = ac
    let accumulated = ''
    let reasoningAccum = ''

    try {
      await api.sendMessageStream(convId, text, settings, ev => {
        if (ev.type === 'warn' && ev.message) {
          onError(ev.message)
        } else if (ev.type === 'memory' && ev.items && !seedPhaseActive) {
          memoryRefsRef.current = ev.items
          streamHandlers.onMemory(ev.items)
        } else if (ev.type === 'tool' && ev.name) {
          streamHandlers.onTool({ name: ev.name!, result: ev.result || '' })
        } else if (ev.type === 'reasoning' && ev.content && settings.show_thinking) {
          reasoningAccum += ev.content
          streamHandlers.onReasoning(reasoningAccum)
        } else if (ev.type === 'token' && ev.content) {
          accumulated += ev.content
          streamHandlers.onToken(accumulated)
        } else if (ev.type === 'done') {
          const refs = memoryRefsRef.current
          const tagParsed = settings.show_thinking ? parseThinkingStream(accumulated) : null
          const thinking = settings.show_thinking
            ? (ev.thinking || reasoningAccum || tagParsed?.thinking || undefined)
            : undefined
          const visible = settings.show_thinking
            ? (ev.content || (reasoningAccum ? accumulated : tagParsed?.content) || accumulated)
            : (ev.content || accumulated)
          const assistant: ChatMessage = {
            id: ev.message_id || `asst-${Date.now()}`,
            role: 'assistant',
            content: visible,
            thinking: thinking || undefined,
            memory_refs: refs.length ? refs : undefined,
            tool_actions: ev.tool_actions?.length ? ev.tool_actions : undefined,
            created_at: new Date().toISOString(),
          }
          onAssistantMessage(assistant)
          streamHandlers.onReset()
          onReloadList()
        } else if (ev.type === 'error') {
          onError(ev.error || t('chat.sendFailed'))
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
      streamHandlers.onReset()
      onReloadConversation(convId)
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
    streamHandlers,
    t,
  ])

  return { send, cancelStream }
}

export { parseThinkingStream }
