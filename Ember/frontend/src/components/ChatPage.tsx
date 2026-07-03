import { useState, useEffect, useRef, useCallback } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import {
  api,
  DEFAULT_LIVE_GROUP_ID,
  isSeedPhaseActive,
  type BreathHit,
  type ChatAttachment,
  type ChatMessage,
  type ChatSettings,
  type ConversationDetail,
  type ConversationSummary,
  type MemoryRef,
} from '../lib/api'
import {
  queryKeys,
  useConversationsQuery,
  useDefaultLiveGroupQuery,
  useMemoryGroupsQuery,
  useSurfacingSettingsQuery,
} from '../lib/queries'
import { ClaudeMascot, useMascotState } from './ClaudeMascot'
import { MemoryCardDetail } from './MemoryCardDetail'
import { ChatMemoryImportPanel } from './ChatMemoryImportPanel'
import { ChatGroupBindPanel } from './ChatGroupBindPanel'
import { parseCardIdFromMemoryRef } from '../lib/memoryCardRef'
import { setLastMemoryGroupId } from '../lib/memoryGroupPrefs'
import { ChatMarkdown } from './ChatMarkdown'
import { useT } from '../contexts/LanguageContext'
import { useIsMobile } from '../lib/useIsMobile'
import { useVisualViewportBottomInset } from '../lib/useVisualViewportBottomInset'
import { toast } from 'sonner'

function IconPlus() {
  return (
    <svg width="18" height="18" viewBox="0 0 18 18" fill="none" aria-hidden>
      <path d="M9 3.5v11M3.5 9h11" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
    </svg>
  )
}

function IconChat() {
  return (
    <svg width="18" height="18" viewBox="0 0 18 18" fill="none" aria-hidden>
      <path
        d="M3.5 4.5h11a1.5 1.5 0 0 1 1.5 1.5v5a1.5 1.5 0 0 1-1.5 1.5H8l-3 2.5V6a1.5 1.5 0 0 1 1.5-1.5Z"
        stroke="currentColor"
        strokeWidth="1.4"
        strokeLinejoin="round"
      />
    </svg>
  )
}

function IconSearch() {
  return (
    <svg width="18" height="18" viewBox="0 0 18 18" fill="none" aria-hidden>
      <circle cx="8" cy="8" r="4.5" stroke="currentColor" strokeWidth="1.4" />
      <path d="M11.5 11.5 15 15" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
    </svg>
  )
}

function IconChevronDown() {
  return (
    <svg width="14" height="14" viewBox="0 0 14 14" fill="none" aria-hidden>
      <path d="M3.5 5.5 7 9l3.5-3.5" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

function IconTrash() {
  return (
    <svg width="15" height="15" viewBox="0 0 15 15" fill="none" aria-hidden>
      <path d="M2.5 4h10M5.5 4V3a1 1 0 0 1 1-1h2a1 1 0 0 1 1 1v1M6 6.5v4M9 6.5v4M4 4l.5 8a1 1 0 0 0 1 .9h4a1 1 0 0 0 1-.9L11 4"
        stroke="currentColor" strokeWidth="1.2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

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

function ChatThinkingBlock({ content }: { content: string }) {
  const { t } = useT()
  const [open, setOpen] = useState(false)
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

function formatMemoryRefLabel(r: MemoryRef, t: (key: string, params?: Record<string, string | number>) => string): string {
  const subject = r.about || r.name
  const head = t('chat.memoryAbout', { subject })
  const snippet = r.preview?.trim()
  return snippet ? `${head} — ${snippet}` : head
}

export function ChatPage({
  onSelectMemory,
}: {
  onSelectMemory?: (item: BreathHit) => void
}) {
  const { t, formatTime } = useT()
  const mascotState = useMascotState()
  const isMobile = useIsMobile()
  const keyboardInset = useVisualViewportBottomInset()
  const queryClient = useQueryClient()
  const [listSearch, setListSearch] = useState<string | undefined>(undefined)
  const { data: conversations = [], isLoading: loadingList } = useConversationsQuery(listSearch)
  const { data: liveGroup } = useDefaultLiveGroupQuery()
  const { data: memoryGroups = [] } = useMemoryGroupsQuery()
  const { data: surfacingSettings } = useSurfacingSettingsQuery()

  function formatConvTime(iso?: string): string {
    if (!iso) return '—'
    const d = new Date(iso)
    const now = new Date()
    const isToday = d.toDateString() === now.toDateString()
    if (isToday) return formatTime(d)
    return `${d.getMonth() + 1}/${d.getDate()}`
  }
  const [activeId, setActiveId]         = useState<string | null>(null)
  const [messages, setMessages]         = useState<ChatMessage[]>([])
  const [input, setInput]               = useState('')
  const [drawerSearch, setDrawerSearch] = useState('')
  const [settings, setSettings]         = useState<ChatSettings>({
    show_thinking: false,
    depth: 'standard',
    auto_surface: true,
  })
  const [streaming, setStreaming]       = useState(false)
  const [streamBuf, setStreamBuf]       = useState('')
  const [streamReasoning, setStreamReasoning] = useState('')
  const [memoryRefs, setMemoryRefs]     = useState<MemoryRef[]>([])
  const [error, setError]               = useState('')
  const [drawerOpen, setDrawerOpen]     = useState(false)
  const [drawerMode, setDrawerMode] = useState<'conversations' | 'memories' | 'import' | 'group'>('conversations')
  const [convMeta, setConvMeta] = useState<Pick<
    ConversationDetail,
    'seeded_card_ids' | 'seeded_segment_groups' | 'seed_injected_index' | 'title' | 'memory_scope'
  > | null>(null)
  const [draftGroupId, setDraftGroupId] = useState<string | null>(null)
  const [defaultLiveGroupId, setDefaultLiveGroupId] = useState<string | null>(DEFAULT_LIVE_GROUP_ID)
  const [groupLabels, setGroupLabels] = useState<Record<string, string>>({})
  const [memoryQuery, setMemoryQuery]   = useState('')
  const [memoryResults, setMemoryResults] = useState<BreathHit[]>([])
  const [memoryLoading, setMemoryLoading] = useState(false)
  const [memorySearched, setMemorySearched] = useState(false)
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null)
  const [moreOpen, setMoreOpen] = useState(false)
  const [newMenuOpen, setNewMenuOpen] = useState(false)
  const [renameId, setRenameId] = useState<string | null>(null)
  const [renameValue, setRenameValue] = useState('')
  const [streamTools, setStreamTools] = useState<Array<{ name: string; result: string }>>([])
  const [pendingAttachments, setPendingAttachments] = useState<ChatAttachment[]>([])
  const [uploading, setUploading] = useState(false)
  const [cardDetailId, setCardDetailId] = useState<string | null>(null)

  const bottomRef = useRef<HTMLDivElement>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)
  const settingsRef = useRef<HTMLDivElement>(null)
  const moreRef = useRef<HTMLDivElement>(null)
  const newMenuRef = useRef<HTMLDivElement>(null)
  const drawerSearchRef = useRef<HTMLInputElement>(null)
  const memorySearchRef = useRef<HTMLInputElement>(null)
  const textareaRef = useRef<HTMLTextAreaElement>(null)
  const memoryRefsRef = useRef<MemoryRef[]>([])
  const abortRef = useRef<AbortController | null>(null)
  const sendingRef = useRef(false)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [mobileRailOpen, setMobileRailOpen] = useState(false)

  const chatLayoutRef = useRef<HTMLDivElement>(null)
  const mobileRailSwipeRef = useRef<{ x: number; y: number } | null>(null)

  const loadList = useCallback(async (q?: string) => {
    const search = q !== undefined ? (q.trim() || undefined) : listSearch
    if (q !== undefined) setListSearch(search)
    await queryClient.invalidateQueries({ queryKey: queryKeys.conversations(search) })
  }, [queryClient, listSearch])

  const loadConversation = useCallback(async (id: string) => {
    try {
      const conv = await api.getConversation(id)
      setMessages(conv.messages || [])
      setConvMeta({
        title: conv.title,
        seeded_card_ids: conv.seeded_card_ids,
        seeded_segment_groups: conv.seeded_segment_groups,
        seed_injected_index: conv.seed_injected_index,
        memory_scope: conv.memory_scope,
      })
      if (conv.settings) {
        setSettings(prev => ({
          show_thinking: !!conv.settings?.show_thinking,
          depth: conv.settings?.depth || 'standard',
          auto_surface: conv.settings?.auto_surface !== undefined
            ? !!conv.settings.auto_surface
            : prev.auto_surface,
        }))
      }
    } catch (e: unknown) {
      setMessages([])
      setConvMeta(null)
      toast.error(e instanceof Error ? e.message : t('common.loadFailed'))
    }
  }, [])

  useEffect(() => {
    if (liveGroup?.id) setDefaultLiveGroupId(liveGroup.id)
  }, [liveGroup?.id])

  useEffect(() => {
    const map: Record<string, string> = {}
    for (const g of memoryGroups) map[g.id] = g.label
    if (liveGroup?.id && liveGroup.label) map[liveGroup.id] = liveGroup.label
    setGroupLabels(map)
  }, [memoryGroups, liveGroup])

  useEffect(() => {
    if (!surfacingSettings) return
    setSettings(prev => ({
      ...prev,
      auto_surface: surfacingSettings.auto_surface_on_message ?? true,
    }))
  }, [surfacingSettings])

  useEffect(() => {
    if (!isMobile) return
    const el = chatLayoutRef.current
    if (!el) return

    const onTouchStart = (e: TouchEvent) => {
      if (mobileRailOpen) return
      const touch = e.touches[0]
      if (!touch || touch.clientX > 28) return
      mobileRailSwipeRef.current = { x: touch.clientX, y: touch.clientY }
    }

    const onTouchMove = (e: TouchEvent) => {
      const start = mobileRailSwipeRef.current
      if (!start || mobileRailOpen) return
      const touch = e.touches[0]
      if (!touch) return
      const dx = touch.clientX - start.x
      const dy = Math.abs(touch.clientY - start.y)
      if (dx > 48 && dy < 60) {
        setMobileRailOpen(true)
        mobileRailSwipeRef.current = null
      }
    }

    const onTouchEnd = () => {
      mobileRailSwipeRef.current = null
    }

    el.addEventListener('touchstart', onTouchStart, { passive: true })
    el.addEventListener('touchmove', onTouchMove, { passive: true })
    el.addEventListener('touchend', onTouchEnd, { passive: true })
    el.addEventListener('touchcancel', onTouchEnd, { passive: true })
    return () => {
      el.removeEventListener('touchstart', onTouchStart)
      el.removeEventListener('touchmove', onTouchMove)
      el.removeEventListener('touchend', onTouchEnd)
      el.removeEventListener('touchcancel', onTouchEnd)
    }
  }, [isMobile, mobileRailOpen])

  useEffect(() => {
    if (activeId) loadConversation(activeId)
    else {
      setMessages([])
      setConvMeta(null)
    }
  }, [activeId, loadConversation])

  const seedPhaseActive = isSeedPhaseActive(convMeta)
  const hasExplicitScope = convMeta?.memory_scope !== undefined
  const effectiveGroupId = hasExplicitScope
    ? convMeta?.memory_scope?.group_ids?.[0] ?? null  // explicit [] → null
    : (draftGroupId ?? defaultLiveGroupId)              // legacy → default
  const scopeLocked = messages.length > 0
  const usingDefaultGroup = Boolean(
    effectiveGroupId && defaultLiveGroupId && effectiveGroupId === defaultLiveGroupId,
  )
  const showExplicitImport = Boolean(
    draftGroupId && defaultLiveGroupId && draftGroupId !== defaultLiveGroupId,
  )

  function groupLabel(id: string | null | undefined): string {
    if (!id) return t('chat.unbound')
    return groupLabels[id] || `${id.slice(0, 8)}…`
  }

  function closeMobileRail() {
    setMobileRailOpen(false)
    setNewMenuOpen(false)
    setMoreOpen(false)
  }

  function openImportDrawer() {
    if (isMobile) closeMobileRail()
    setDrawerMode('import')
    setDrawerOpen(true)
    setConfirmDeleteId(null)
  }

  function handleMemoryImported(groupId: string, label: string) {
    setDraftGroupId(groupId)
    setGroupLabels(prev => ({ ...prev, [groupId]: label }))
    setLastMemoryGroupId(groupId)
    closeDrawer()
  }

  function openGroupBind() {
    if (isMobile) closeMobileRail()
    setDrawerMode('group')
    setDrawerOpen(true)
    setConfirmDeleteId(null)
  }

  function handleGroupBind(groupId: string, label: string) {
    setDraftGroupId(groupId)
    setGroupLabels(prev => ({ ...prev, [groupId]: label }))
    closeDrawer()
  }

  async function cancelMemoryScope() {
    if (scopeLocked) return
    if (activeId && messages.length === 0) {
      try {
        await api.deleteConversation(activeId)
      } catch (e: unknown) {
        toast.error(e instanceof Error ? e.message : t('common.operationFailed'))
      }
      setActiveId(null)
      setConvMeta(null)
    }
    setDraftGroupId(null)
  }

  async function createConversationWithScope() {
    const explicitId =
      draftGroupId && draftGroupId !== defaultLiveGroupId ? draftGroupId : null
    // If explicitly set to null, create with empty array (no group binding)
    const groupIds = draftGroupId === null ? [] : (explicitId ? [explicitId] : undefined)
    return api.createConversation(
      groupIds !== undefined ? { memoryGroupIds: groupIds } : {},
    )
  }

  function handleNewChat(nextDraftGroupId?: string | null) {
    if (isMobile) closeMobileRail()
    setActiveId(null)
    setMessages([])
    setConvMeta(null)
    setStreamBuf('')
    setMemoryRefs([])
    setError('')
    setDraftGroupId(nextDraftGroupId ?? null)
    closeDrawer()
  }

  function handleNewChatFresh() {
    handleNewChat(defaultLiveGroupId)
    setNewMenuOpen(false)
  }

  function handleNewChatBlank() {
    handleNewChat(null)
    setNewMenuOpen(false)
  }

  function handleNewChatWithImport() {
    handleNewChat()
    openImportDrawer()
    setNewMenuOpen(false)
  }

  function handleMemoryRefClick(ref: MemoryRef) {
    const cardId = parseCardIdFromMemoryRef(ref)
    if (cardId) {
      setCardDetailId(cardId)
      return
    }
    onSelectMemory?.({
      id: ref.id,
      name: ref.about || ref.name,
      content_preview: ref.preview,
    })
  }

  function renderMemoryRefLabel(r: MemoryRef, clickable = true) {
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
  }

function IconImport() {
  return (
    <svg width="18" height="18" viewBox="0 0 18 18" fill="none" aria-hidden>
      <path d="M9 3v8M6 8l3 3 3-3" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M4 14h10" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
    </svg>
  )
}

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, streamBuf])

  useEffect(() => {
    if (!settingsOpen && !moreOpen && !newMenuOpen) return
    const close = (e: MouseEvent) => {
      if (settingsOpen && settingsRef.current && !settingsRef.current.contains(e.target as Node)) {
        setSettingsOpen(false)
      }
      if (moreOpen && moreRef.current && !moreRef.current.contains(e.target as Node)) {
        setMoreOpen(false)
      }
      if (newMenuOpen && newMenuRef.current && !newMenuRef.current.contains(e.target as Node)) {
        setNewMenuOpen(false)
      }
    }
    document.addEventListener('mousedown', close)
    return () => document.removeEventListener('mousedown', close)
  }, [settingsOpen, moreOpen, newMenuOpen])

  useEffect(() => {
    if (!newMenuOpen && !moreOpen) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setNewMenuOpen(false)
        setMoreOpen(false)
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [newMenuOpen, moreOpen])

  useEffect(() => {
    const el = textareaRef.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`
  }, [input])

  useEffect(() => {
    if (!drawerOpen) return
    const ref = drawerMode === 'memories' ? memorySearchRef : drawerSearchRef
    ref.current?.focus()
  }, [drawerOpen, drawerMode])

  function openConversationDrawer() {
    if (isMobile) closeMobileRail()
    setDrawerMode('conversations')
    setDrawerOpen(true)
    setConfirmDeleteId(null)
  }

  function toggleConversationDrawer() {
    if (drawerOpen && drawerMode === 'conversations') {
      closeDrawer()
    } else {
      openConversationDrawer()
    }
  }

  function openMemorySearch() {
    if (isMobile) closeMobileRail()
    setDrawerMode('memories')
    setDrawerOpen(true)
    setConfirmDeleteId(null)
  }

  function closeDrawer() {
    setDrawerOpen(false)
    setConfirmDeleteId(null)
  }

  function selectConversation(id: string) {
    setActiveId(id)
    closeDrawer()
  }

  async function handleMemorySearch() {
    const q = memoryQuery.trim()
    if (!q) return
    setMemoryLoading(true)
    setMemorySearched(true)
    try {
      const data = await api.breath({ query: q, top_k: 20 })
      const hits: BreathHit[] = data?.hits ?? data?.results ?? []
      const maxScore = Math.max(...hits.map(h => h.retrieval_score ?? h.score ?? 0), 0.001)
      setMemoryResults(hits.map(h => ({
        ...h,
        normalized: (h.retrieval_score ?? h.score ?? 0) / maxScore,
      })))
    } catch (e: unknown) {
      setMemoryResults([])
      toast.error(e instanceof Error ? e.message : t('common.loadFailed'))
    } finally {
      setMemoryLoading(false)
    }
  }

  async function handleDrawerSearch() {
    setListSearch(drawerSearch.trim() || undefined)
  }

  async function handleDelete(id: string) {
    try {
      await api.deleteConversation(id)
      await queryClient.invalidateQueries({ queryKey: queryKeys.conversations(listSearch) })
      if (activeId === id) {
        setActiveId(null)
        setMessages([])
        setStreamBuf('')
      }
      setConfirmDeleteId(null)
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : t('chat.deleteFailed'))
    }
  }

  async function persistSettings(next: ChatSettings) {
    setSettings(next)
    if (activeId) {
      await api.patchConversation(activeId, next).catch(e => {
        toast.error(e instanceof Error ? e.message : t('common.saveFailed'))
      })
    }
  }

  function startRename(c: ConversationSummary, e: React.MouseEvent) {
    e.stopPropagation()
    setRenameId(c.id)
    setRenameValue(c.title)
  }

  async function commitRename(id: string) {
    const title = renameValue.trim()
    if (!title) { setRenameId(null); return }
    try {
      await api.patchConversation(id, { title })
      await queryClient.invalidateQueries({ queryKey: queryKeys.conversations(listSearch) })
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : t('chat.renameFailed'))
    } finally {
      setRenameId(null)
    }
  }

  async function handleExport() {
    if (!activeId) { setError(t('chat.selectConversation')); return }
    try {
      const conv = await api.getConversation(activeId)
      const blob = new Blob([JSON.stringify(conv, null, 2)], { type: 'application/json' })
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `vestige-chat-${activeId}.json`
      a.click()
      URL.revokeObjectURL(url)
      setMoreOpen(false)
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : t('chat.exportFailed'))
    }
  }

  async function handleClearContext() {
    if (!activeId) return
    if (!confirm(t('chat.clearConfirm'))) return
    try {
      await api.clearConversation(activeId)
      setMessages([])
      setStreamBuf('')
      setMoreOpen(false)
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : t('chat.clearFailed'))
    }
  }

  async function handleDeleteCurrent() {
    if (!activeId) return
    if (!confirm(t('chat.deleteConfirm'))) return
    await handleDelete(activeId)
    setMoreOpen(false)
  }

  function handleCancelStream() {
    abortRef.current?.abort()
    abortRef.current = null
    setStreaming(false)
    setStreamBuf('')
  }

  async function ensureConversationId(): Promise<string> {
    if (activeId) return activeId
    const conv = await createConversationWithScope()
    setActiveId(conv.id)
    return conv.id
  }

  async function handleAttachPick(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file || uploading) return
    setError('')
    setUploading(true)
    try {
      const convId = await ensureConversationId()
      const meta = await api.uploadAttachment(convId, file)
      setPendingAttachments(prev => [...prev, meta])
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : t('chat.uploadFailed'))
    } finally {
      setUploading(false)
    }
  }

  function removePendingAttachment(id: string) {
    setPendingAttachments(prev => prev.filter(a => a.id !== id))
  }

  async function handleSend() {
    const text = input.trim()
    const attachIds = pendingAttachments.map(a => a.id)
    if ((!text && attachIds.length === 0) || streaming || sendingRef.current) return
    sendingRef.current = true
    setError('')
    setInput('')
    const sentAttachments = [...pendingAttachments]
    setPendingAttachments([])

    let convId = activeId
    if (!convId) {
      const conv = await createConversationWithScope()
      convId = conv.id
      setActiveId(convId)
    }

    const userMsg: ChatMessage = {
      id: `local-${Date.now()}`,
      role: 'user',
      content: text || (sentAttachments.length ? t('chat.attachmentCount', { n: sentAttachments.length }) : ''),
      attachments: sentAttachments.length ? sentAttachments : undefined,
      created_at: new Date().toISOString(),
    }
    setMessages(prev => [...prev, userMsg])
    setStreaming(true)
    setStreamBuf('')
    setStreamReasoning('')
    setMemoryRefs([])
    memoryRefsRef.current = []

    setStreamTools([])
    api.tick(1).catch(e => {
      toast.error(e instanceof Error ? e.message : t('common.operationFailed'))
    })

    const ac = new AbortController()
    abortRef.current = ac
    let accumulated = ''
    let reasoningAccum = ''
    try {
      await api.sendMessageStream(convId, text, settings, ev => {
        if (ev.type === 'warn' && ev.message) {
          setError(ev.message)
        } else if (ev.type === 'memory' && ev.items && !seedPhaseActive) {
          memoryRefsRef.current = ev.items
          setMemoryRefs(ev.items)
        } else if (ev.type === 'tool' && ev.name) {
          setStreamTools(prev => [...prev, { name: ev.name!, result: ev.result || '' }])
        } else if (ev.type === 'reasoning' && ev.content && settings.show_thinking) {
          reasoningAccum += ev.content
          setStreamReasoning(reasoningAccum)
        } else if (ev.type === 'token' && ev.content) {
          accumulated += ev.content
          setStreamBuf(accumulated)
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
          setMessages(prev => [...prev, assistant])
          setStreamBuf('')
          setStreamReasoning('')
          loadList()
        } else if (ev.type === 'error') {
          setError(ev.error || t('chat.sendFailed'))
        }
      }, ac.signal, attachIds)
    } catch (e: unknown) {
      if (e instanceof Error && e.name === 'AbortError') {
        setError(t('chat.sendCancelled'))
      } else {
        setError(e instanceof Error ? e.message : t('chat.sendFailed'))
      }
    } finally {
      abortRef.current = null
      sendingRef.current = false
      setStreaming(false)
      setStreamBuf('')
      setStreamReasoning('')
      if (convId) loadConversation(convId)
    }
  }

  const streamTagParsed = settings.show_thinking ? parseThinkingStream(streamBuf) : null
  const streamDisplay = settings.show_thinking
    ? {
        thinking: streamReasoning || streamTagParsed?.thinking || '',
        content: streamReasoning ? streamBuf : (streamTagParsed?.content || streamBuf),
      }
    : { thinking: '', content: streamBuf }

  return (
    <div
      ref={chatLayoutRef}
      className="chat-layout"
      style={isMobile ? { '--chat-keyboard-offset': `${keyboardInset}px` } as React.CSSProperties : undefined}
    >
      {isMobile && (
        <>
          {!mobileRailOpen && (
            <button
              type="button"
              className="chat-rail-handle"
              aria-label={t('chat.openTools')}
              onClick={() => setMobileRailOpen(true)}
            >
              <span className="chat-rail-handle-chevron" aria-hidden>››</span>
            </button>
          )}
          <button
            type="button"
            className={`chat-rail-backdrop${mobileRailOpen ? ' visible' : ''}`}
            aria-label={t('nav.closeMenu')}
            aria-hidden={!mobileRailOpen}
            tabIndex={mobileRailOpen ? 0 : -1}
            onClick={closeMobileRail}
          />
        </>
      )}
      {/* Left rail — icons + mascot */}
      <aside className={`chat-rail${isMobile ? ' chat-rail--drawer' : ''}${isMobile && mobileRailOpen ? ' open' : ''}`}>
        <div className="chat-rail-icons">
          <div className="chat-rail-new-wrap" ref={newMenuRef}>
            <button
              className={`chat-rail-btn${newMenuOpen ? ' active' : ''}`}
              title={t('chat.newConversation')}
              aria-expanded={newMenuOpen}
              aria-haspopup="menu"
              onClick={() => setNewMenuOpen(o => !o)}
            >
              <IconPlus />
            </button>
            {newMenuOpen && (
              <div className="chat-more-menu chat-new-menu" role="menu">
                <button type="button" role="menuitem" onClick={handleNewChatFresh}>
                  {t('chat.brandNew')}
                </button>
                <button type="button" role="menuitem" onClick={handleNewChatBlank}>
                  {t('chat.blankNew')}
                </button>
                <button type="button" role="menuitem" onClick={handleNewChatWithImport}>
                  {t('chat.importNew')}
                </button>
              </div>
            )}
          </div>
          <button
            className={`chat-rail-btn${drawerOpen && drawerMode === 'conversations' ? ' active' : ''}`}
            title={t('chat.conversationList')}
            onClick={toggleConversationDrawer}
          >
            <IconChat />
          </button>
          <button
            className={`chat-rail-btn${drawerOpen && drawerMode === 'import' ? ' active' : ''}`}
            title={t('chat.importMemory')}
            onClick={openImportDrawer}
          >
            <IconImport />
          </button>
          <button
            className={`chat-rail-btn${drawerOpen && drawerMode === 'memories' ? ' active' : ''}`}
            title={t('chat.searchMemory')}
            onClick={openMemorySearch}
          >
            <IconSearch />
          </button>
          <div className="chat-rail-more-wrap" ref={moreRef}>
            <button
              className={`chat-rail-btn${moreOpen ? ' active' : ''}`}
              title={t('chat.more')}
              onClick={() => setMoreOpen(o => !o)}
            >
              <IconChevronDown />
            </button>
            {moreOpen && (
              <div className="chat-more-menu">
                <button type="button" onClick={handleExport}>{t('chat.exportJson')}</button>
                <button type="button" onClick={handleClearContext} disabled={!activeId}>{t('chat.clearContext')}</button>
                <button type="button" onClick={handleDeleteCurrent} disabled={!activeId}>{t('chat.deleteCurrent')}</button>
              </div>
            )}
          </div>
        </div>
        {!isMobile && (
          <div className="chat-rail-mascot">
            <ClaudeMascot state={mascotState} compact />
          </div>
        )}
      </aside>

      {/* Drawer overlay */}
      <div
        className={`chat-drawer-backdrop${drawerOpen ? ' visible' : ''}`}
        onClick={closeDrawer}
        aria-hidden={!drawerOpen}
      />

      {/* Conversation drawer — always mounted for slide animation */}
      <div
        className={`chat-drawer${drawerOpen ? ' open' : ''}${isMobile ? ' chat-drawer--from-right' : ''}`}
        aria-hidden={!drawerOpen}
      >
        {drawerMode === 'conversations' ? (
          <>
        <input
          ref={drawerSearchRef}
          className="chat-drawer-search"
          placeholder={t('chat.searchConversations')}
          value={drawerSearch}
          onChange={e => setDrawerSearch(e.target.value)}
          onKeyDown={e => { if (e.key === 'Enter') handleDrawerSearch() }}
        />
        <div className="chat-drawer-list">
          {loadingList && <div className="chat-drawer-empty">{t('common.loading')}</div>}
          {!loadingList && conversations.length === 0 && (
            <div className="chat-drawer-empty">{t('chat.noConversations')}</div>
          )}
          {conversations.map(c => (
            <div
              key={c.id}
              className={`chat-drawer-item${activeId === c.id ? ' active' : ''}`}
              onClick={() => renameId !== c.id && selectConversation(c.id)}
              onContextMenu={e => startRename(c, e)}
            >
              <div className="chat-drawer-item-body">
                {renameId === c.id ? (
                  <input
                    className="chat-drawer-rename"
                    value={renameValue}
                    autoFocus
                    onClick={e => e.stopPropagation()}
                    onChange={e => setRenameValue(e.target.value)}
                    onKeyDown={e => {
                      if (e.key === 'Enter') commitRename(c.id)
                      if (e.key === 'Escape') setRenameId(null)
                    }}
                    onBlur={() => commitRename(c.id)}
                  />
                ) : (
                  <>
                    <div className="chat-drawer-item-title">{c.title}</div>
                    {c.memory_group_id && (
                      <div className="chat-drawer-item-seed">
                        {t('chat.memoryGroup', { label: groupLabel(c.memory_group_id) })}
                      </div>
                    )}
                    {c.seeded_segment_count || c.seeded_card_count ? (
                      <div className="chat-drawer-item-seed">
                        {c.seeded_segment_count
                          ? t('chat.fromSegments', { n: c.seeded_segment_count })
                          : t('chat.fromCards', { n: c.seeded_card_count ?? 0 })}
                        {c.seed_phase_active ? t('chat.seeding') : t('chat.seeded')}
                      </div>
                    ) : null}
                    <div className="chat-drawer-item-time">{formatConvTime(c.updated_at)}</div>
                  </>
                )}
              </div>
              {confirmDeleteId === c.id ? (
                <div className="chat-drawer-confirm" onClick={e => e.stopPropagation()}>
                  <span>{t('chat.confirmDelete')}</span>
                  <button type="button" onClick={() => handleDelete(c.id)}>{t('common.yes')}</button>
                  <button type="button" onClick={() => setConfirmDeleteId(null)}>{t('common.no')}</button>
                </div>
              ) : (
                <button
                  type="button"
                  className="chat-drawer-delete"
                  title={t('common.delete')}
                  onClick={e => { e.stopPropagation(); setConfirmDeleteId(c.id) }}
                >
                  <IconTrash />
                </button>
              )}
            </div>
          ))}
        </div>
          </>
        ) : drawerMode === 'memories' ? (
          <>
            <div className="chat-drawer-title">{t('chat.searchMemoryTitle')}</div>
            <input
              ref={memorySearchRef}
              className="chat-drawer-search"
              placeholder={t('chat.searchPlaceholder')}
              value={memoryQuery}
              onChange={e => setMemoryQuery(e.target.value)}
              onKeyDown={e => { if (e.key === 'Enter') handleMemorySearch() }}
            />
            <div className="chat-drawer-list">
              {memoryLoading && <div className="chat-drawer-empty">{t('chat.searching')}</div>}
              {!memoryLoading && memorySearched && memoryResults.length === 0 && (
                <div className="chat-drawer-empty">{t('chat.noResults')}</div>
              )}
              {!memoryLoading && !memorySearched && (
                <div className="chat-drawer-empty">{t('chat.searchHint')}</div>
              )}
              {memoryResults.map((r, i) => (
                <div
                  key={r.id}
                  className="chat-drawer-item chat-drawer-memory-item"
                  onClick={() => {
                    onSelectMemory?.(r)
                    closeDrawer()
                  }}
                >
                  <span className="chat-drawer-memory-rank">{i + 1}</span>
                  <div className="chat-drawer-item-body">
                    <div className="chat-drawer-item-title">{r.name || r.id}</div>
                    {r.content_preview && (
                      <div className="chat-drawer-memory-preview">{r.content_preview}</div>
                    )}
                    {/* Reverie v2: activation path breadcrumbs */}
                    {r.spreading_activation != null && r.spreading_activation > 0 && (
                      <div className="chat-memory-activation">
                        {r.is_seed ? (
                          <span className="activation-seed">{t('chat.seedMemory')}</span>
                        ) : (
                          <span className="activation-path">
                            ↗ {r.activation_source?.join(' → ') ?? ''}
                            <span className="activation-hops">{t('chat.hops', { n: r.activation_hops ?? 0 })}</span>
                          </span>
                        )}
                        <span className="activation-score">
                          {t('chat.activation', { n: ((r.spreading_activation ?? 0) * 100).toFixed(0) })}
                        </span>
                      </div>
                    )}
                  </div>
                  <span className="chat-drawer-memory-score">
                    {(r.normalized ?? 0).toFixed(1)}
                  </span>
                </div>
              ))}
            </div>
          </>
        ) : drawerMode === 'import' ? (
          <ChatMemoryImportPanel
            onClose={closeDrawer}
            onImported={handleMemoryImported}
          />
        ) : drawerMode === 'group' ? (
          <ChatGroupBindPanel
            value={draftGroupId}
            onConfirm={handleGroupBind}
            onClose={closeDrawer}
          />
        ) : null}
      </div>

      {/* Right — messages + input */}
      <div className="chat-main">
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
                  <button type="button" className="chat-scope-change" onClick={openImportDrawer}>
                    {t('chat.importMemory')}
                  </button>
                  <button type="button" className="chat-scope-change" onClick={openGroupBind}>
                    {t('chat.change')}
                  </button>
                  {showExplicitImport ? (
                    <button type="button" className="chat-scope-change chat-scope-cancel" onClick={() => { void cancelMemoryScope() }}>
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
              <div key={m.id} className={`chat-bubble-wrap ${m.role}`}>
                <div className={`chat-bubble ${m.role}`}>
                  {m.role === 'assistant' && m.thinking && settings.show_thinking && (
                    <ChatThinkingBlock content={m.thinking} />
                  )}
                  <ChatMarkdown content={m.content} />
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
                  {m.tool_actions && m.tool_actions.length > 0 && (
                    <div className="chat-memory-refs">
                      {t('chat.memoryTools', { names: m.tool_actions.map(a => a.name).join(' · ') })}
                    </div>
                  )}
                </div>
              </div>
            ))}
            {streaming && streamTools.length > 0 && (
              <div className="chat-memory-refs" style={{ margin: '0 0 8px 12px' }}>
                {t('chat.processingMemory', { names: streamTools.map(st => st.name).join(' · ') })}
              </div>
            )}
            {streaming && (streamBuf || streamDisplay.thinking) && (
              <div className="chat-bubble-wrap assistant">
                <div className="chat-bubble assistant streaming">
                  {streamDisplay.thinking && settings.show_thinking && (
                    <ChatThinkingBlock content={streamDisplay.thinking} />
                  )}
                  {streamDisplay.content && <ChatMarkdown content={streamDisplay.content} />}
                  <span className="chat-cursor">▍</span>
                </div>
              </div>
            )}
            {error && <div className="chat-error">{error}</div>}
            <div ref={bottomRef} />
          </div>
        </div>

        <div className="chat-input-area">
          <input
            ref={fileInputRef}
            type="file"
            className="chat-file-input"
            accept=".png,.jpg,.jpeg,.gif,.webp,.pdf,.txt,.md,.json,.csv"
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
                  onChange={e => setInput(e.target.value)}
                  onKeyDown={e => {
                    if (e.key === 'Enter' && !e.shiftKey) {
                      e.preventDefault()
                      handleSend()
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
                      <div className="chat-settings-label">{t('chat.thinkingDepth')}</div>
                      {(['fast', 'standard', 'deep'] as const).map(d => (
                        <label key={d} className="chat-settings-item">
                          <input
                            type="radio"
                            name="depth"
                            checked={settings.depth === d}
                            onChange={() => persistSettings({ ...settings, depth: d })}
                          />
                          {d === 'fast' ? t('chat.depthFast') : d === 'standard' ? t('chat.depthStandard') : t('chat.depthDeep')}
                        </label>
                      ))}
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
                            onClick={() => { setSettingsOpen(false); openImportDrawer() }}
                          >
                            {t('chat.importMemory')}
                          </button>
                          <button
                            type="button"
                            className="chat-settings-scope-btn"
                            onClick={() => { setSettingsOpen(false); openGroupBind() }}
                          >
                            {t('chat.bindMemoryGroup')}
                          </button>
                        </>
                      )}
                      <div className="chat-settings-label chat-settings-muted">{t('chat.conversationMode')}</div>
                      <div className="chat-settings-item chat-settings-muted">{t('chat.projectChatMode')}</div>
                    </div>
                  )}
                </div>
            {streaming ? (
              <button className="chat-send-btn chat-cancel-btn" onClick={handleCancelStream}>{t('chat.cancelSend')}</button>
            ) : (
              <button
                className="chat-send-btn"
                onClick={handleSend}
                disabled={!input.trim() && pendingAttachments.length === 0}
              >
                {t('chat.send')}
              </button>
            )}
              </div>
            </div>
          </div>
        </div>
      </div>

      {cardDetailId && (
        <MemoryCardDetail
          cardId={cardDetailId}
          onClose={() => setCardDetailId(null)}
        />
      )}
    </div>
  )
}
