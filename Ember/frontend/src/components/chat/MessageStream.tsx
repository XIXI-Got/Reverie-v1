import { useState, useEffect, useRef, useCallback, useMemo, useDeferredValue, memo, type ReactNode } from 'react'
import {
  api,
  type BreathHit,
  type ChatAttachment,
  type ChatMessage,
  type ChatSettings,
  type ChatTokenUsage,
  type ChatTurnTiming,
  CHAT_MAX_OUTPUT_TOKENS_MAX,
  CHAT_MAX_OUTPUT_TOKENS_MIN,
  type ConversationDetail,
  type MemoryRef,
  type PersonaAnchorInfo,
  type ProjectSummary,
} from '../../lib/api'
import { parseCardIdFromMemoryRef } from '../../lib/memoryCardRef'
import { ChatMarkdown } from '../ChatMarkdown'
import { useT } from '../../contexts/LanguageContext'
import { useIsMobile } from '../../lib/useIsMobile'
import { queryKeys, useConfigQuery } from '../../lib/queries'
import { useQueryClient } from '@tanstack/react-query'
import { BUDGET_PRESET_META } from '../../lib/budgetPresets'
import { IconPlus, IconSendUp, IconStopSquare } from './chatIcons'
import { parseThinkingStream, useChatStream, type ToolMarkupConfirm } from './useChatStream'
import { ChatContextMeter, ChatThinkingIndicator, ChatTimingStrip, ChatTraceList } from './ChatStreamChrome'
import { formatRelativeChatTime } from '../../lib/formatRelativeTime'
import {
  contextWindowForModel,
  estimateTokensApprox,
  type ContextUsage,
} from '../../lib/contextMeter'
import type { ChatTracePart, ConflictReportEntry } from '../../lib/api'
import {
  appendThinkingPart,
  resolveMessageTrace,
  upsertToolPart,
} from '../../lib/chatTrace'

function formatMemoryRefLabel(r: MemoryRef, t: (key: string, params?: Record<string, string | number>) => string): string {
  const subject = r.about || r.name
  const head = t('chat.memoryAbout', { subject })
  const snippet = r.preview?.trim()
  return snippet ? `${head} — ${snippet}` : head
}

export type MessageStreamProps = {
  messages: ChatMessage[]
  setMessages: React.Dispatch<React.SetStateAction<ChatMessage[]>>
  settings: ChatSettings
  persistSettings: (next: ChatSettings) => void
  conversationId: string | null
  convMeta: Pick<
    ConversationDetail,
    'seeded_card_ids' | 'seeded_segment_groups' | 'seed_injected_index' | 'title' | 'memory_scope' | 'mode' | 'project_id'
  > | null
  seedPhaseActive: boolean
  effectiveGroupId: string | null
  usingDefaultGroup: boolean
  scopeLocked: boolean
  showExplicitImport: boolean
  groupLabel: (id: string | null | undefined) => string
  chatMode: 'chat' | 'project'
  projectId: string
  projects: ProjectSummary[]
  onChatModeChange: (mode: 'chat' | 'project') => void
  onProjectBind: (projectId: string) => void
  onProjectCreate: (path: string) => Promise<void>
  error: string
  setError: (msg: string) => void
  ensureConversationId: () => Promise<string>
  loadList: () => Promise<void>
  loadConversation: (id: string) => Promise<void>
  onStreamSettled?: (id: string) => void
  onSelectMemory?: (item: BreathHit) => void
  onCardDetail: (cardId: string) => void
  onOpenImportDrawer: () => void
  onOpenGroupBind: () => void
  onCancelMemoryScope: () => void
  onOpenGroupDetail?: (groupId: string) => void
  onOpenConflict?: (conflicts: ConflictReportEntry[]) => void
}

const ATTACH_ACCEPT_EXTS = new Set([
  '.png', '.jpg', '.jpeg', '.gif', '.webp', '.pdf', '.txt', '.md', '.json', '.csv',
])

const ATTACH_ACCEPT_MIME = new Set([
  'image/png', 'image/jpeg', 'image/gif', 'image/webp',
  'application/pdf', 'text/plain', 'text/markdown', 'application/json', 'text/csv',
])

function fileExt(name: string): string {
  const i = name.lastIndexOf('.')
  return i >= 0 ? name.slice(i).toLowerCase() : ''
}

function isAttachableFile(file: File): boolean {
  if (ATTACH_ACCEPT_EXTS.has(fileExt(file.name || ''))) return true
  if (file.type && (file.type.startsWith('image/') || ATTACH_ACCEPT_MIME.has(file.type))) return true
  return false
}

function filesFromDataTransfer(data: DataTransfer | null): File[] {
  if (!data) return []
  const seen = new Set<string>()
  const out: File[] = []
  const push = (f: File | null) => {
    if (!f || !isAttachableFile(f)) return
    const key = `${f.name}|${f.size}|${f.type}|${f.lastModified}`
    if (seen.has(key)) return
    seen.add(key)
    out.push(f)
  }
  for (const f of Array.from(data.files || [])) push(f)
  for (const item of Array.from(data.items || [])) {
    if (item.kind !== 'file') continue
    push(item.getAsFile())
  }
  return out
}

function resizeTextarea(el: HTMLTextAreaElement | null) {
  if (!el) return
  el.style.height = 'auto'
  el.style.height = `${Math.min(el.scrollHeight, 160)}px`
}

/** Memoized so composer keystrokes do not re-parse every bubble's markdown. */
const ChatHistoryBubble = memo(function ChatHistoryBubble({
  message: m,
  onOpenConflict,
  renderMemoryRefLabel,
  formatTime,
  t,
}: {
  message: ChatMessage
  onOpenConflict?: (conflicts: ConflictReportEntry[]) => void
  renderMemoryRefLabel: (r: MemoryRef, clickable?: boolean) => ReactNode
  formatTime: (date: Date | string | number, options?: Intl.DateTimeFormatOptions) => string
  t: (key: string, params?: Record<string, string | number>) => string
}) {
  const ts = formatRelativeChatTime(m.created_at, t, formatTime)
  return (
    <div className={`chat-bubble-wrap ${m.role}`}>
      <div className="chat-bubble-meta">
        <time className="chat-msg-time" dateTime={m.created_at} title={ts.full}>{ts.label}</time>
      </div>
      <div className={`chat-bubble ${m.role}`}>
        {m.role === 'assistant' && (
          <ChatTraceList
            parts={resolveMessageTrace(m)}
            thinkingDefaultOpen={!m.content?.trim()}
          />
        )}
        {m.content?.trim() ? <ChatMarkdown content={m.content} /> : null}
        {m.role === 'assistant' && m.conflict_hint && m.conflicts?.length ? (
          <button
            type="button"
            className="chat-conflict-badge"
            onClick={() => onOpenConflict?.(m.conflicts!)}
          >
            ⚠ {t('chat.memoryConflict')}
          </button>
        ) : null}
        {m.attachments && m.attachments.length > 0 && (
          <div className="chat-attachments">
            {m.attachments.map(a => (
              a.mime_type?.startsWith('image/') ? (
                <a key={a.id} href={a.url} target="_blank" rel="noreferrer">
                  <img className="chat-attach-img" src={a.url} alt={a.filename || t('common.attachment')} />
                </a>
              ) : (
                <a key={a.id} className="chat-attach-link" href={a.url} target="_blank" rel="noreferrer">
                  📎 {a.filename || a.id}
                </a>
              )
            ))}
          </div>
        )}
        {m.memory_refs && m.memory_refs.length > 0 && (
          <div className="chat-memory-refs">
            {m.memory_refs.map(r => (
              <div key={r.id} className="chat-memory-ref-item">
                {renderMemoryRefLabel(r)}
              </div>
            ))}
          </div>
        )}
        {m.role === 'assistant' && m.timing && (
          <ChatTimingStrip timing={m.timing} />
        )}
      </div>
    </div>
  )
})

function looksLikeLocalFilePath(text: string): boolean {
  const t = text.trim().replace(/^"+|"+$/g, '')
  if (!t || t.includes(String.fromCharCode(10)) || t.length > 512) return false
  const hasSep = t.includes('/') || t.indexOf(String.fromCharCode(92)) >= 0
  if (/^[a-zA-Z]:/.test(t) && hasSep) return true
  if (t.startsWith(String.fromCharCode(92, 92))) return true
  if (t.toLowerCase().startsWith('file:')) return true
  return ATTACH_ACCEPT_EXTS.has(fileExt(t)) && hasSep
}

const PASTE_AS_FILE_CHARS = 8000

async function filesFromClipboardApi(): Promise<File[]> {
  if (!navigator.clipboard || typeof navigator.clipboard.read !== 'function') return []
  try {
    const items = await navigator.clipboard.read()
    const out: File[] = []
    for (const item of items) {
      for (const type of item.types) {
        // Don't turn ordinary copied text into a .txt attachment — that stole
        // short pastes. Long text is handled in handleComposerPaste.
        if (type === 'text/plain' || type === 'text/html') continue
        if (!type.startsWith('image/') && !ATTACH_ACCEPT_MIME.has(type)) continue
        const blob = await item.getType(type)
        const ext =
          type === 'image/png' ? '.png'
          : type === 'image/jpeg' ? '.jpg'
          : type === 'image/webp' ? '.webp'
          : type === 'image/gif' ? '.gif'
          : type === 'application/pdf' ? '.pdf'
          : ''
        if (!ext) continue
        out.push(new File([blob], `clipboard-${Date.now()}${ext}`, { type: blob.type || type }))
      }
    }
    return out.filter(isAttachableFile)
  } catch {
    return []
  }
}



const LLM_PRESET_MODELS = [
  'deepseek-chat',
  'deepseek-reasoner',
  'deepseek-v4-flash',
  'deepseek-v4-pro',
  'qwen38-local',
]

export function MessageStream({
  messages,
  setMessages,
  settings,
  persistSettings,
  conversationId,
  convMeta,
  seedPhaseActive,
  effectiveGroupId,
  usingDefaultGroup,
  scopeLocked,
  showExplicitImport,
  groupLabel,
  chatMode,
  projectId,
  projects,
  onChatModeChange,
  onProjectBind,
  onProjectCreate,
  error,
  setError,
  ensureConversationId,
  loadList,
  loadConversation,
  onStreamSettled,
  onSelectMemory,
  onCardDetail,
  onOpenImportDrawer,
  onOpenGroupBind,
  onCancelMemoryScope,
  onOpenGroupDetail,
  onOpenConflict,
}: MessageStreamProps) {
  const { t, formatTime } = useT()
  const isMobile = useIsMobile()
  const queryClient = useQueryClient()
  const { data: runtimeConfig } = useConfigQuery()

  const [input, setInput] = useState('')
  const deferredInput = useDeferredValue(input)
  const [streaming, setStreaming] = useState(false)
  const [streamBuf, setStreamBuf] = useState('')
  const [streamReasoning, setStreamReasoning] = useState('')
  const [streamTrace, setStreamTrace] = useState<ChatTracePart[]>([])
  const [streamPhase, setStreamPhase] = useState<string | null>(null)
  const [streamTiming, setStreamTiming] = useState<ChatTurnTiming | null>(null)
  const [contextUsage, setContextUsage] = useState<ContextUsage | null>(null)
  const [newProjectName, setNewProjectName] = useState('')
  const [creatingProject, setCreatingProject] = useState(false)
  const boundProject = projects.find(p => p.id === projectId)
  const [memoryRefs, setMemoryRefs] = useState<MemoryRef[]>([])
  const [pendingAttachments, setPendingAttachments] = useState<ChatAttachment[]>([])
  const [uploading, setUploading] = useState(false)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [modelDrawerOpen, setModelDrawerOpen] = useState(false)
  const [sessionPersona, setSessionPersona] = useState<PersonaAnchorInfo | null>(null)
  const [sessionPersonaLoading, setSessionPersonaLoading] = useState(false)
  const [scenePreset, setScenePreset] = useState<string | null>(null)
  const [chatModel, setChatModel] = useState<string | null>(null)
  const [modelSaving, setModelSaving] = useState(false)
  const [modelDraft, setModelDraft] = useState('')
  const [modelCustomMode, setModelCustomMode] = useState(false)
  const [localMaxTokens, setLocalMaxTokens] = useState(settings.max_output_tokens)

  useEffect(() => {
    setLocalMaxTokens(settings.max_output_tokens)
  }, [settings.max_output_tokens])

  const bottomRef = useRef<HTMLDivElement>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)
  const composerAreaRef = useRef<HTMLDivElement>(null)
  const uploadingRef = useRef(false)
  const settingsRef = useRef<HTMLDivElement>(null)
  const modelDrawerRef = useRef<HTMLDivElement>(null)
  const textareaRef = useRef<HTMLTextAreaElement>(null)

  const [streamConflicts, setStreamConflicts] = useState<ConflictReportEntry[]>([])
  const [markupConfirm, setMarkupConfirm] = useState<ToolMarkupConfirm | null>(null)
  const [markupConfirmBusy, setMarkupConfirmBusy] = useState(false)

  const streamHandlers = useMemo(() => ({
    onReset: () => {
      setStreamBuf('')
      setStreamReasoning('')
      setStreamTrace([])
      setMemoryRefs([])
      setStreamConflicts([])
      setStreamPhase(null)
      setStreamTiming(null)
      setMarkupConfirm(null)
    },
    onToken: setStreamBuf,
    onReasoning: (delta: string, accumulated: string) => {
      setStreamReasoning(accumulated)
      setStreamTrace(prev => appendThinkingPart(prev, delta))
    },
    onTool: (tool: { name: string; result: string; status?: 'running' | 'done' }) => {
      setStreamTrace(prev => upsertToolPart(prev, tool))
    },
    onMemory: setMemoryRefs,
    onPersona: () => {},
    onConflict: (conflicts: ConflictReportEntry[] | undefined) => {
      if (conflicts?.length) setStreamConflicts(conflicts)
    },
    onStatus: setStreamPhase,
    onTiming: setStreamTiming,
    onContext: setContextUsage,
    onToolMarkupConfirm: setMarkupConfirm,
  }), [])

  const resolveMarkupConfirm = useCallback(async (accept: boolean) => {
    if (!markupConfirm || !conversationId || markupConfirmBusy) return
    setMarkupConfirmBusy(true)
    setError('')
    try {
      const res = await api.confirmToolMarkup(conversationId, {
        confirm_id: markupConfirm.confirm_id,
        accept,
      })
      setMarkupConfirm(null)
      const mid = res.message_id || markupConfirm.message_id
      if (mid && res.content != null) {
        setMessages(prev => prev.map(m => {
          if (m.id !== mid) return m
          return {
            ...m,
            content: res.content || m.content,
            tool_actions: res.tool_actions?.length ? res.tool_actions : m.tool_actions,
            trace: res.trace?.length ? res.trace : m.trace,
          }
        }))
      } else {
        await loadConversation(conversationId)
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : t('chat.toolMarkupConfirmFailed'))
    } finally {
      setMarkupConfirmBusy(false)
    }
  }, [markupConfirm, conversationId, markupConfirmBusy, loadConversation, setError, setMessages, t])

  const handleTurnMeta = useCallback((meta: { model?: string; usage?: ChatTokenUsage | null }) => {
    if (meta.model) setChatModel(meta.model)
  }, [])

  const { send, cancelStream } = useChatStream({
    settings,
    seedPhaseActive,
    ensureConversationId,
    onUserMessage: msg => setMessages(prev => [...prev, msg]),
    onAssistantMessage: msg => setMessages(prev => [...prev, msg]),
    onReloadList: () => { void loadList() },
    onReloadConversation: id => { void loadConversation(id) },
    onStreamSettled,
    onError: setError,
    onStreamingChange: setStreaming,
    onTurnMeta: handleTurnMeta,
    streamHandlers,
    t,
  })

  const streamTagParsed = parseThinkingStream(streamBuf)
  const streamDisplay = {
    thinking: streamReasoning || streamTagParsed.thinking || '',
    content: streamReasoning ? streamBuf : (streamTagParsed.content || streamBuf),
  }
  const streamTraceView = useMemo(() => {
    if (streamTrace.length) return streamTrace
    // Tag-parsed thinking from content when no reasoning SSE
    if (streamTagParsed.thinking) {
      return [{ type: 'thinking' as const, content: streamTagParsed.thinking }]
    }
    return []
  }, [streamTrace, streamTagParsed.thinking])

  const displayModel = chatModel || runtimeConfig?.dehydration?.model || '—'
  const conversationTokens = useMemo(() => {
    return messages.reduce((n, m) => {
      const val = Number(m.timing?.total_tokens || 0)
      return n + (Number.isFinite(val) ? val : 0)
    }, 0)
  }, [messages])
  const lastTurnTokens = useMemo(() => {
    const fromStream = streamTiming?.total_tokens
    if (typeof fromStream === 'number' && fromStream > 0) return fromStream
    for (let i = messages.length - 1; i >= 0; i--) {
      const val = Number(messages[i].timing?.total_tokens || 0)
      if (val > 0) return val
    }
    return null
  }, [messages, streamTiming])

  useEffect(() => {
    setContextUsage(null)
    setMarkupConfirm(null)
  }, [conversationId])

  const contextMeter = useMemo(() => {
    const fromMsg = [...messages].reverse().find(m => Number(m.timing?.context_tokens || 0) > 0)
    const limit = Number(contextUsage?.limit || fromMsg?.timing?.context_limit || 0)
      || contextWindowForModel(displayModel)
    let used: number | null = typeof contextUsage?.used === 'number' ? contextUsage.used : null
    if (used == null && fromMsg) used = Number(fromMsg.timing?.context_tokens || 0)
    if (used == null || used <= 0) {
      used = messages.reduce((n, m) => n + estimateTokensApprox(m.content || ''), 0)
    }
    if (!streaming && deferredInput.trim()) used += estimateTokensApprox(deferredInput)
    return { used, limit }
  }, [contextUsage, messages, deferredInput, displayModel, streaming])

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, streamBuf, streamTrace, streamPhase, streaming])

  useEffect(() => {
    if (!settingsOpen) return
    let cancelled = false
    setSessionPersonaLoading(true)
    void (async () => {
      try {
        let info: PersonaAnchorInfo | null = null
        if (conversationId) {
          const res = await api.getConversationPersona(conversationId)
          info = res.persona
        } else if (effectiveGroupId) {
          const res = await api.getMemoryGroupPersona(effectiveGroupId)
          info = res.persona
        }
        if (!cancelled) setSessionPersona(info)
      } catch {
        if (!cancelled) setSessionPersona(null)
      } finally {
        if (!cancelled) setSessionPersonaLoading(false)
      }
    })()
    return () => { cancelled = true }
  }, [settingsOpen, conversationId, effectiveGroupId])

  function personaSourceLabel(source: PersonaAnchorInfo['source']): string {
    if (source === 'group') return t('chat.personaSourceGroup')
    if (source === 'calibration') return t('chat.personaSourceCalibration')
    return t('chat.personaSourceDefault')
  }

  useEffect(() => {
    if (!settingsOpen) return
    const close = (e: MouseEvent) => {
      if (settingsRef.current && !settingsRef.current.contains(e.target as Node)) {
        setSettingsOpen(false)
      }
    }
    document.addEventListener('mousedown', close)
    return () => document.removeEventListener('mousedown', close)
  }, [settingsOpen])

  useEffect(() => {
    if (!settingsOpen) return
    let cancelled = false
    void api.getContextBudgetSettings()
      .then(s => {
        if (!cancelled) setScenePreset(s.last_applied_preset ?? null)
      })
      .catch(() => {
        if (!cancelled) setScenePreset(null)
      })
    return () => { cancelled = true }
  }, [settingsOpen])

  useEffect(() => {
    if (!modelDrawerOpen) return
    const close = (e: MouseEvent) => {
      if (modelDrawerRef.current && !modelDrawerRef.current.contains(e.target as Node)) {
        setModelDrawerOpen(false)
      }
    }
    document.addEventListener('mousedown', close)
    return () => document.removeEventListener('mousedown', close)
  }, [modelDrawerOpen])

  useEffect(() => {
    if (!modelDrawerOpen) return
    const current = (chatModel || runtimeConfig?.dehydration?.model || '').trim()
    const lower = current.toLowerCase()
    if (current && LLM_PRESET_MODELS.includes(lower)) {
      setModelDraft(lower)
      setModelCustomMode(false)
    } else {
      setModelDraft(current)
      setModelCustomMode(true)
    }
  }, [modelDrawerOpen, chatModel, runtimeConfig?.dehydration?.model])

  async function saveChatModel(nextModel: string) {
    const model = nextModel.trim()
    if (!model || modelSaving) return
    setModelSaving(true)
    try {
      await api.updateConfig({ dehydration: { model } })
      setChatModel(model)
      await queryClient.invalidateQueries({ queryKey: queryKeys.config })
      setModelDrawerOpen(false)
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : t('config.configSaveFailed'))
    } finally {
      setModelSaving(false)
    }
  }

  useEffect(() => {
    resizeTextarea(textareaRef.current)
  }, [conversationId])

  const handleMemoryRefClick = useCallback((ref: MemoryRef) => {
    const cardId = parseCardIdFromMemoryRef(ref)
    if (cardId) {
      onCardDetail(cardId)
      return
    }
    onSelectMemory?.({
      id: ref.id,
      name: ref.about || ref.name,
      content_preview: ref.preview,
    })
  }, [onCardDetail, onSelectMemory])

  const renderMemoryRefLabel = useCallback((r: MemoryRef, clickable = true) => {
    const label = formatMemoryRefLabel(r, t)
    if (!clickable) return <>{t('chat.surfaced', { label })}</>
    return (
      <button
        type="button"
        className="chat-memory-ref-btn"
        onClick={() => handleMemoryRefClick(r)}
      >
        {t('chat.surfaced', { label })}
      </button>
    )
  }, [handleMemoryRefClick, t])

  async function uploadFiles(files: File[]) {
    const list = files.filter(isAttachableFile)
    if (!list.length || uploadingRef.current || streaming) return
    setError('')
    uploadingRef.current = true
    setUploading(true)
    try {
      const convId = await ensureConversationId()
      for (const file of list) {
        const meta = await api.uploadAttachment(convId, file)
        setPendingAttachments(prev => [...prev, meta])
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : t('chat.uploadFailed'))
    } finally {
      uploadingRef.current = false
      setUploading(false)
    }
  }

  async function handleAttachPick(e: React.ChangeEvent<HTMLInputElement>) {
    const picked = Array.from(e.target.files || [])
    e.target.value = ''
    if (!picked.length) return
    await uploadFiles(picked)
  }

  async function ingestClipboard(data: DataTransfer | null, plainText: string) {
    let files = filesFromDataTransfer(data)
    if (!files.length) files = await filesFromClipboardApi()
    if (files.length) {
      await uploadFiles(files)
      return true
    }
    if (looksLikeLocalFilePath(plainText)) {
      setError(t('chat.pasteFileBlocked'))
      return true
    }
    if (plainText.length >= PASTE_AS_FILE_CHARS) {
      const file = new File(
        [plainText],
        `paste-${Date.now()}.txt`,
        { type: 'text/plain' },
      )
      await uploadFiles([file])
      return true
    }
    return false
  }

  function handleComposerPaste(e: React.ClipboardEvent) {
    const plain = e.clipboardData?.getData('text/plain') || ''
    const syncFiles = filesFromDataTransfer(e.clipboardData)
    if (syncFiles.length || looksLikeLocalFilePath(plain) || plain.length >= PASTE_AS_FILE_CHARS) {
      e.preventDefault()
    }
    void ingestClipboard(e.clipboardData, plain)
  }

  function handleComposerDrop(e: React.DragEvent) {
    const files = filesFromDataTransfer(e.dataTransfer)
    if (!files.length) {
      setError(t('chat.dropFileUnsupported'))
      return
    }
    e.preventDefault()
    e.stopPropagation()
    void uploadFiles(files)
  }

  function removePendingAttachment(id: string) {
    setPendingAttachments(prev => prev.filter(a => a.id !== id))
  }

  async function handleSend() {
    const text = input.trim()
    const attachIds = pendingAttachments.map(a => a.id)
    if ((!text && attachIds.length === 0) || streaming) return
    setInput('')
    const sentAttachments = [...pendingAttachments]
    setPendingAttachments([])
    await send(text, sentAttachments, attachIds)
  }

  return (
    <div className="chat-main">
      {conversationId && (
        <div className="chat-title-bar">
          <h1 className="chat-title">{convMeta?.title?.trim() || t('chat.untitled')}</h1>
          {effectiveGroupId && (
            <button
              type="button"
              className="chat-title-group"
              onClick={() => onOpenGroupDetail?.(effectiveGroupId)}
              title={t('chat.openMemoryGroup')}
            >
              {groupLabel(effectiveGroupId)}
            </button>
          )}
        </div>
      )}
      {effectiveGroupId ? (
        <div className="chat-seed-banner">
          <span>
            {t('chat.memoryGroup', { label: groupLabel(effectiveGroupId) })}
            {usingDefaultGroup && !scopeLocked ? (
              <span className="chat-scope-default-tag">{t('chat.defaultTag')}</span>
            ) : null}
            {scopeLocked ? (
              <span className="chat-scope-locked">{t('chat.lockedTag')}</span>
            ) : (
              <>
                <button type="button" className="chat-scope-change" onClick={onOpenImportDrawer}>
                  {t('chat.importMemory')}
                </button>
                <button type="button" className="chat-scope-change" onClick={onOpenGroupBind}>
                  {t('chat.change')}
                </button>
                {showExplicitImport ? (
                  <button type="button" className="chat-scope-change chat-scope-cancel" onClick={() => { void onCancelMemoryScope() }}>
                    {t('chat.cancelImport')}
                  </button>
                ) : null}
              </>
            )}
          </span>
          {seedPhaseActive && (convMeta?.seeded_segment_groups?.length || convMeta?.seeded_card_ids?.length) ? (
            <span className="chat-seed-banner-extra">
              {t('chat.seedInjecting')}
            </span>
          ) : null}
        </div>
      ) : null}
      <div className="chat-messages">
        <div className="chat-messages-inner">
          {messages.length === 0 && !streaming && (
            <div className="chat-empty">{t('chat.emptyState')}</div>
          )}
          {messages.map(m => (
            <ChatHistoryBubble
              key={m.id}
              message={m}
              onOpenConflict={onOpenConflict}
              renderMemoryRefLabel={renderMemoryRefLabel}
              formatTime={formatTime}
              t={t}
            />
          ))}
          {streaming && (
            <div className="chat-bubble-wrap assistant">
              <div className={`chat-bubble assistant streaming`}>
                {(!streamBuf && !streamTraceView.length) && (
                  <ChatThinkingIndicator phase={streamPhase} />
                )}
                {streamTraceView.length > 0 && (
                  <ChatTraceList parts={streamTraceView} thinkingDefaultOpen />
                )}
                {streamDisplay.content && <ChatMarkdown content={streamDisplay.content} />}
                {streamConflicts.length > 0 && (
                  <button
                    type="button"
                    className="chat-conflict-badge"
                    onClick={() => onOpenConflict?.(streamConflicts)}
                  >
                    ⚠ {t('chat.memoryConflict')}
                  </button>
                )}
                {(streamBuf || streamDisplay.thinking) && <span className="chat-cursor">▍</span>}
                {streamTiming && <ChatTimingStrip timing={streamTiming} />}
              </div>
            </div>
          )}
          {error && <div className="chat-error">{error}</div>}
          {markupConfirm && (
            <div className="chat-tool-markup-confirm" role="group" aria-label={t('chat.toolMarkupConfirmTitle')}>
              <div className="chat-tool-markup-confirm-title">{t('chat.toolMarkupConfirmTitle')}</div>
              <p className="chat-tool-markup-confirm-hint">{t('chat.toolMarkupConfirmHint')}</p>
              <ul className="chat-tool-markup-confirm-tools">
                {(markupConfirm.tools || []).map((tool, i) => (
                  <li key={`${tool.name || 'tool'}-${i}`}>
                    <code>{tool.summary || tool.name || 'tool'}</code>
                  </li>
                ))}
              </ul>
              <div className="chat-tool-markup-confirm-actions">
                <button
                  type="button"
                  className="config-btn"
                  disabled={markupConfirmBusy}
                  onClick={() => { void resolveMarkupConfirm(true) }}
                >
                  {markupConfirmBusy ? t('chat.toolMarkupConfirmWorking') : t('chat.toolMarkupConfirmYes')}
                </button>
                <button
                  type="button"
                  className="config-btn config-btn-sm"
                  disabled={markupConfirmBusy}
                  onClick={() => { void resolveMarkupConfirm(false) }}
                >
                  {t('chat.toolMarkupConfirmNo')}
                </button>
              </div>
            </div>
          )}
          <div ref={bottomRef} />
        </div>
      </div>

      <div
        ref={composerAreaRef}
        className="chat-input-area"
        onDragOver={e => {
          if (Array.from(e.dataTransfer?.types || []).includes('Files')) {
            e.preventDefault()
            e.dataTransfer.dropEffect = 'copy'
          }
        }}
        onDrop={handleComposerDrop}
      >
        <input
          ref={fileInputRef}
          type="file"
          className="chat-file-input"
          accept=".png,.jpg,.jpeg,.gif,.webp,.pdf,.txt,.md,.json,.csv"
          multiple
          onChange={handleAttachPick}
        />
        {pendingAttachments.length > 0 && (
          <div className="chat-pending-attachments">
            {pendingAttachments.map(a => (
              <span key={a.id} className="chat-pending-chip">
                {a.filename || a.id}
                <button type="button" onClick={() => removePendingAttachment(a.id)}>×</button>
              </span>
            ))}
          </div>
        )}
        {memoryRefs.length > 0 && streaming && !seedPhaseActive && (
          <div className="chat-memory-hint">
            {memoryRefs.map(r => (
              <div key={r.id}>{renderMemoryRefLabel(r)}</div>
            ))}
          </div>
        )}
        <div className="chat-input-box">
          <div className="chat-input-row">
            <div className="chat-input-main">
              <button
                className="chat-attach-btn"
                title={t('chat.addAttachment')}
                disabled={streaming || uploading}
                onClick={() => fileInputRef.current?.click()}
              >
                <IconPlus />
              </button>
              <textarea
                ref={textareaRef}
                className="chat-textarea"
                placeholder={t('chat.inputPlaceholder')}
                rows={1}
                value={input}
                onChange={e => {
                  setInput(e.target.value)
                  resizeTextarea(e.target)
                }}
                onPaste={handleComposerPaste}
                onKeyDown={e => {
                  if (e.key === 'Enter' && !e.shiftKey) {
                    e.preventDefault()
                    void handleSend()
                  }
                }}
                onFocus={() => {
                  if (!isMobile) return
                  requestAnimationFrame(() => {
                    textareaRef.current?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
                  })
                }}
                disabled={streaming}
              />
            </div>
          </div>
          <div className="chat-input-footer">
            <div className="chat-input-meta" ref={modelDrawerRef}>
              <button
                type="button"
                className={`chat-input-meta-model chat-model-adjust-btn${modelDrawerOpen ? ' open' : ''}`}
                onClick={() => setModelDrawerOpen(o => !o)}
                title={t('chat.modelAdjust')}
              >
                {displayModel}
              </button>
              <span className="chat-input-meta-sep" aria-hidden>·</span>
              <ChatContextMeter used={contextMeter.used} limit={contextMeter.limit} />
              <span className="chat-input-meta-sep" aria-hidden>·</span>
              <span className="chat-input-meta-tokens">
                {conversationTokens > 0
                  ? t('chat.tokenUsage', {
                      turn: lastTurnTokens ?? 0,
                      total: conversationTokens,
                    })
                  : t('chat.tokenUsageEmpty')}
              </span>
              {modelDrawerOpen && (
                <div className="chat-model-drawer" role="dialog" aria-label={t('chat.modelAdjust')}>
                  <div className="chat-model-drawer-title">{t('chat.modelAdjust')}</div>
                  {!modelCustomMode ? (
                    <div className="model-btn-group">
                      {LLM_PRESET_MODELS.map(m => (
                        <button
                          key={m}
                          type="button"
                          className={`filter-btn${modelDraft === m ? ' active' : ''}`}
                          disabled={modelSaving}
                          onClick={() => { void saveChatModel(m) }}
                        >
                          {m.toUpperCase()}
                        </button>
                      ))}
                      <button
                        type="button"
                        className="filter-btn filter-btn-more"
                        onClick={() => setModelCustomMode(true)}
                      >
                        {t('config.customModel')}
                      </button>
                    </div>
                  ) : (
                    <div className="chat-model-drawer-custom">
                      <input
                        className="config-input"
                        type="text"
                        value={modelDraft}
                        onChange={e => setModelDraft(e.target.value)}
                        placeholder={t('config.modelPlaceholder')}
                      />
                      <div className="chat-model-drawer-actions">
                        <button
                          type="button"
                          className="config-btn config-btn-sm"
                          disabled={modelSaving || !modelDraft.trim()}
                          onClick={() => { void saveChatModel(modelDraft) }}
                        >
                          {modelSaving ? '…' : t('common.save')}
                        </button>
                        <button
                          type="button"
                          className="detail-action-btn"
                          onClick={() => setModelCustomMode(false)}
                        >
                          {t('config.modelPresets')}
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>
            <div className="chat-input-actions">
              <div className="chat-settings-wrap" ref={settingsRef}>
                <button
                  className={`chat-settings-btn${settingsOpen ? ' open' : ''}`}
                  onClick={() => setSettingsOpen(o => !o)}
                >
                  {t('chat.modeAdjust')}
                </button>
                {settingsOpen && (
                  <div className="chat-settings-menu">
                    <label className="chat-settings-item">
                      <input
                        type="checkbox"
                        checked={settings.auto_surface}
                        onChange={e => persistSettings({ ...settings, auto_surface: e.target.checked })}
                      />
                      {t('chat.autoSurface')}
                    </label>
                    <label className="chat-settings-item">
                      <input
                        type="checkbox"
                        checked={settings.show_thinking}
                        onChange={e => persistSettings({ ...settings, show_thinking: e.target.checked })}
                      />
                      {t('chat.showThinking')}
                    </label>
                    <div className="chat-settings-label">{t('chat.maxOutputTokens')}</div>
                    <label className="chat-settings-item chat-settings-slider">
                      <input
                        type="range"
                        min={CHAT_MAX_OUTPUT_TOKENS_MIN}
                        max={CHAT_MAX_OUTPUT_TOKENS_MAX}
                        step={100}
                        value={localMaxTokens}
                        onChange={e => {
                          const next = parseInt(e.target.value, 10)
                          setLocalMaxTokens(next)
                          void persistSettings({ ...settings, max_output_tokens: next })
                        }}
                      />
                      <span className="chat-settings-slider-val">
                        {localMaxTokens === 0 ? t('chat.maxOutputTokensUnlimited') : localMaxTokens}
                      </span>
                    </label>
                    <div className="chat-settings-label">{t('chat.currentMemoryGroup')}</div>
                    <div className="chat-settings-item chat-settings-muted">
                      {groupLabel(effectiveGroupId)}
                      {scopeLocked ? t('chat.lockedTag') : ''}
                    </div>
                    {!scopeLocked && (
                      <>
                        <button
                          type="button"
                          className="chat-settings-scope-btn"
                          onClick={() => { setSettingsOpen(false); onOpenImportDrawer() }}
                        >
                          {t('chat.importMemory')}
                        </button>
                        <button
                          type="button"
                          className="chat-settings-scope-btn"
                          onClick={() => { setSettingsOpen(false); onOpenGroupBind() }}
                        >
                          {t('chat.bindMemoryGroup')}
                        </button>
                      </>
                    )}
                    <div className="chat-settings-label">{t('chat.sessionPersona')}</div>
                    {sessionPersonaLoading ? (
                      <div className="chat-settings-item chat-settings-muted">{t('common.loading')}</div>
                    ) : sessionPersona ? (
                      <>
                        <div className="chat-settings-item chat-settings-muted">
                          {t('chat.personaSource')}: {personaSourceLabel(sessionPersona.source)}
                        </div>
                        {sessionPersona.adopted_at ? (
                          <div className="chat-settings-item chat-settings-muted">
                            {t('chat.personaAdoptedAt')}: {formatTime(new Date(sessionPersona.adopted_at))}
                          </div>
                        ) : null}
                        {sessionPersona.calibration_score != null ? (
                          <div className="chat-settings-item chat-settings-muted">
                            {t('chat.personaCalibrationScore')}: {Math.round(sessionPersona.calibration_score)}
                          </div>
                        ) : null}
                        <pre className="chat-settings-persona-anchor">{sessionPersona.anchor}</pre>
                      </>
                    ) : (
                      <div className="chat-settings-item chat-settings-muted">{t('chat.sessionPersonaEmpty')}</div>
                    )}
                    <div className="chat-settings-label">{t('chat.scenePresetType')}</div>
                    <div className="chat-settings-item chat-settings-muted">
                      {scenePreset && BUDGET_PRESET_META[scenePreset]
                        ? t(BUDGET_PRESET_META[scenePreset].labelKey)
                        : (scenePreset || t('config.currentPresetCustomShort'))}
                    </div>
                    <div className="chat-settings-label">{t('chat.conversationMode')}</div>
                    <div className="chat-settings-mode-row">
                      <button
                        type="button"
                        className={`chat-settings-mode-btn${chatMode === 'chat' ? ' active' : ''}`}
                        onClick={() => onChatModeChange('chat')}
                      >
                        {t('chat.modeChat')}
                      </button>
                      <button
                        type="button"
                        className={`chat-settings-mode-btn${chatMode === 'project' ? ' active' : ''}`}
                        onClick={() => onChatModeChange('project')}
                      >
                        {t('chat.modeProject')}
                      </button>
                    </div>
                    {chatMode === 'project' && (
                      <div className="chat-settings-project">
                        <div className="chat-settings-item chat-settings-muted">
                          {projectId
                            ? (boundProject?.name || projectId)
                            : t('chat.noProjectBound')}
                        </div>
                        {boundProject?.root ? (
                          <div className="chat-settings-item chat-settings-muted chat-settings-root" title={boundProject.root}>
                            {t('chat.projectRootLabel')}: {boundProject.root}
                          </div>
                        ) : null}
                        <select
                          className="chat-settings-select"
                          value={projectId}
                          onChange={e => onProjectBind(e.target.value)}
                        >
                          <option value="">{t('chat.selectProject')}</option>
                          {projects.map(p => (
                            <option key={p.id} value={p.id}>
                              {p.root ? `${p.name} — ${p.root}` : p.name}
                            </option>
                          ))}
                        </select>
                        <div className="chat-settings-new-project">
                          <input
                            type="text"
                            className="chat-settings-input"
                            value={newProjectName}
                            placeholder={t('chat.newProjectName')}
                            onChange={e => setNewProjectName(e.target.value)}
                            onKeyDown={e => {
                              if (e.key === 'Enter') {
                                e.preventDefault()
                                const path = newProjectName.trim()
                                if (!path || creatingProject) return
                                setCreatingProject(true)
                                void onProjectCreate(path).then(() => setNewProjectName('')).finally(() => setCreatingProject(false))
                              }
                            }}
                          />
                          <button
                            type="button"
                            className="chat-settings-scope-btn"
                            disabled={!newProjectName.trim() || creatingProject}
                            onClick={() => {
                              const path = newProjectName.trim()
                              if (!path || creatingProject) return
                              setCreatingProject(true)
                              void onProjectCreate(path).then(() => setNewProjectName('')).finally(() => setCreatingProject(false))
                            }}
                          >
                            {t('chat.createProject')}
                          </button>
                        </div>
                        <div className="chat-settings-item chat-settings-muted">{t('chat.projectWorkspaceHint')}</div>
                      </div>
                    )}
                  </div>
                )}
              </div>
              {streaming ? (
                <button
                  type="button"
                  className="chat-send-btn chat-send-icon-btn chat-cancel-btn"
                  onClick={cancelStream}
                  title={t('chat.cancelSend')}
                  aria-label={t('chat.cancelSend')}
                >
                  <IconStopSquare />
                </button>
              ) : (
                <button
                  type="button"
                  className="chat-send-btn chat-send-icon-btn"
                  onClick={() => { void handleSend() }}
                  disabled={!input.trim() && pendingAttachments.length === 0}
                  title={t('chat.send')}
                  aria-label={t('chat.send')}
                >
                  <IconSendUp />
                </button>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
