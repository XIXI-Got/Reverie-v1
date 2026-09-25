import { useState, useEffect, useRef, useCallback } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import {
  api,
  DEFAULT_LIVE_GROUP_ID,
  isSeedPhaseActive,
  type EmergeHit,
  type ChatMessage,
  type ChatSettings,
  resolveMaxOutputTokens,
  CHAT_MAX_OUTPUT_TOKENS_DEFAULT,
  type ConflictReportEntry,
  type ConversationDetail,
} from '../lib/api'
import {
  queryKeys,
  useConversationsQuery,
  useDefaultLiveGroupQuery,
  useMemoryGroupsQuery,
  useProjectsQuery,
  useSurfacingSettingsQuery,
} from '../lib/queries'
import { ClaudeMascot, useMascotState } from './ClaudeMascot'
import { MemoryCardDetail } from './MemoryCardDetail'
import { setLastMemoryGroupId } from '../lib/memoryGroupPrefs'
import { useT } from '../contexts/LanguageContext'
import { useIsMobile } from '../lib/useIsMobile'
import { useVisualViewportBottomInset } from '../lib/useVisualViewportBottomInset'
import { toast } from 'sonner'
import { IconPlus, IconChat, IconSearch, IconChevronDown, IconImport } from './chat/chatIcons'
import { MemoryDrawer, type DrawerMode } from './chat/MemoryDrawer'
import { MessageStream } from './chat/MessageStream'
import { mergeConversationMessages } from '../lib/mergeChatMessages'

export function ChatPage({
  onSelectMemory,
  onOpenConflict,
  onGroupDetail,
}: {
  onSelectMemory?: (item: EmergeHit) => void
  onOpenConflict?: (conflicts: ConflictReportEntry[], sessionId: string) => void
  onGroupDetail?: (groupId: string) => void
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
  const { data: projects = [] } = useProjectsQuery()
  const { data: surfacingSettings } = useSurfacingSettingsQuery()

  function formatConvTime(iso?: string): string {
    if (!iso) return '—'
    const d = new Date(iso)
    const now = new Date()
    const isToday = d.toDateString() === now.toDateString()
    if (isToday) return formatTime(d)
    return `${d.getMonth() + 1}/${d.getDate()}`
  }

  const [activeId, setActiveId] = useState<string | null>(null)
  const [messages, setMessages] = useState<ChatMessage[]>([])
  /** Suppress loadConversation while first message creates a new conv (Strict Mode safe). */
  const suppressLoadForConvIdRef = useRef<string | null>(null)
  const [drawerSearch, setDrawerSearch] = useState('')
  const [settings, setSettings] = useState<ChatSettings>({
    show_thinking: false,
    depth: 'standard',
    max_output_tokens: CHAT_MAX_OUTPUT_TOKENS_DEFAULT,
    auto_surface: true,
  })
  const [error, setError] = useState('')
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [drawerMode, setDrawerMode] = useState<DrawerMode>('conversations')
  const [convMeta, setConvMeta] = useState<Pick<
    ConversationDetail,
    'seeded_card_ids' | 'seeded_segment_groups' | 'seed_injected_index' | 'title' | 'memory_scope' | 'mode' | 'project_id'
  > | null>(null)
  const [draftGroupId, setDraftGroupId] = useState<string | null>(null)
  const [draftMode, setDraftMode] = useState<'chat' | 'project'>('chat')
  const [draftProjectId, setDraftProjectId] = useState('')
  const [defaultLiveGroupId, setDefaultLiveGroupId] = useState<string | null>(DEFAULT_LIVE_GROUP_ID)
  const [groupLabels, setGroupLabels] = useState<Record<string, string>>({})
  const [memoryQuery, setMemoryQuery] = useState('')
  const [memoryResults, setMemoryResults] = useState<EmergeHit[]>([])
  const [memoryLoading, setMemoryLoading] = useState(false)
  const [memorySearched, setMemorySearched] = useState(false)
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null)
  const [moreOpen, setMoreOpen] = useState(false)
  const [newMenuOpen, setNewMenuOpen] = useState(false)
  const [renameId, setRenameId] = useState<string | null>(null)
  const [renameValue, setRenameValue] = useState('')
  const [cardDetailId, setCardDetailId] = useState<string | null>(null)

  const moreRef = useRef<HTMLDivElement>(null)
  const newMenuRef = useRef<HTMLDivElement>(null)
  const chatLayoutRef = useRef<HTMLDivElement>(null)
  const mobileRailSwipeRef = useRef<{ x: number; y: number } | null>(null)
  const [mobileRailOpen, setMobileRailOpen] = useState(false)

  const loadList = useCallback(async (q?: string) => {
    const search = q !== undefined ? (q.trim() || undefined) : listSearch
    if (q !== undefined) setListSearch(search)
    await queryClient.invalidateQueries({ queryKey: queryKeys.conversations(search) })
  }, [queryClient, listSearch])

  const loadConversation = useCallback(async (id: string, opts?: { preserveOptimistic?: boolean }) => {
    try {
      const conv = await api.getConversation(id)
      setMessages(prev => {
        const server = conv.messages || []
        if (opts?.preserveOptimistic) {
          return mergeConversationMessages(server, prev)
        }
        if (server.length === 0 && prev.length > 0) return prev
        return server
      })
      setConvMeta({
        title: conv.title,
        seeded_card_ids: conv.seeded_card_ids,
        seeded_segment_groups: conv.seeded_segment_groups,
        seed_injected_index: conv.seed_injected_index,
        memory_scope: conv.memory_scope,
        mode: conv.mode === 'project' ? 'project' : 'chat',
        project_id: conv.project_id || '',
      })
      if (conv.settings) {
        setSettings(prev => ({
          show_thinking: !!conv.settings?.show_thinking,
          depth: conv.settings?.depth || 'standard',
          max_output_tokens: resolveMaxOutputTokens(conv.settings),
          auto_surface: conv.settings?.auto_surface !== undefined
            ? !!conv.settings.auto_surface
            : prev.auto_surface,
        }))
      }
    } catch (e: unknown) {
      setMessages(prev => (prev.length > 0 ? prev : []))
      if (suppressLoadForConvIdRef.current !== id) {
        setConvMeta(null)
      }
      toast.error(e instanceof Error ? e.message : t('common.loadFailed'))
    }
  }, [t])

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
    if (!activeId) {
      setMessages([])
      setConvMeta(null)
      suppressLoadForConvIdRef.current = null
      return
    }
    if (suppressLoadForConvIdRef.current === activeId) return
    void loadConversation(activeId)
  }, [activeId, loadConversation])

  const reloadConversationAfterStream = useCallback(async (id: string) => {
    suppressLoadForConvIdRef.current = null
    await loadConversation(id, { preserveOptimistic: true })
  }, [loadConversation])

  const settleStream = useCallback((_id: string) => {
    suppressLoadForConvIdRef.current = null
  }, [])

  const seedPhaseActive = isSeedPhaseActive(convMeta)
  const hasExplicitScope = convMeta?.memory_scope !== undefined
  const effectiveGroupId = hasExplicitScope
    ? convMeta?.memory_scope?.group_ids?.[0] ?? null
    : (draftGroupId ?? defaultLiveGroupId)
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

  function closeDrawer() {
    setDrawerOpen(false)
    setConfirmDeleteId(null)
  }

  function closeRailPopups() {
    setNewMenuOpen(false)
    setMoreOpen(false)
  }

  /** Open + menu; close more-menu and any drawer (mutual exclusion). */
  function toggleNewMenu() {
    setMoreOpen(false)
    setNewMenuOpen(o => {
      const next = !o
      if (next) closeDrawer()
      return next
    })
  }

  /** Open more menu; close + menu and any drawer. */
  function toggleMoreMenu() {
    setNewMenuOpen(false)
    setMoreOpen(o => {
      const next = !o
      if (next) closeDrawer()
      return next
    })
  }

  function openImportDrawer() {
    if (isMobile) closeMobileRail()
    closeRailPopups()
    setDrawerMode('import')
    setDrawerOpen(true)
    setConfirmDeleteId(null)
  }

  function openPersonaDrawer() {
    if (isMobile) closeMobileRail()
    closeRailPopups()
    setActiveId(null)
    setMessages([])
    setConvMeta(null)
    setError('')
    setDraftGroupId(null)
    setDrawerMode('persona')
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
    closeRailPopups()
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
    const groupIds = draftGroupId === null ? [] : (explicitId ? [explicitId] : undefined)
    return api.createConversation(
      groupIds !== undefined
        ? { memoryGroupIds: groupIds, mode: draftMode, projectId: draftProjectId || undefined }
        : { mode: draftMode, projectId: draftProjectId || undefined },
    )
  }

  function handleNewChat(nextDraftGroupId?: string | null) {
    if (isMobile) closeMobileRail()
    setActiveId(null)
    setMessages([])
    setConvMeta(null)
    setError('')
    setDraftGroupId(nextDraftGroupId ?? null)
    setDraftMode('chat')
    setDraftProjectId('')
    closeDrawer()
  }

  function openConversationDrawer() {
    if (isMobile) closeMobileRail()
    closeRailPopups()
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
    closeRailPopups()
    setDrawerMode('memories')
    setDrawerOpen(true)
    setConfirmDeleteId(null)
  }

  async function ensureConversationId(): Promise<string> {
    if (activeId) return activeId
    const conv = await createConversationWithScope()
    suppressLoadForConvIdRef.current = conv.id
    setActiveId(conv.id)
    setConvMeta({
      title: conv.title,
      seeded_card_ids: conv.seeded_card_ids,
      seeded_segment_groups: conv.seeded_segment_groups,
      seed_injected_index: conv.seed_injected_index,
      memory_scope: conv.memory_scope,
      mode: conv.mode === 'project' ? 'project' : 'chat',
      project_id: conv.project_id || '',
    })
    return conv.id
  }

  async function handleMemorySearch() {
    const q = memoryQuery.trim()
    if (!q) return
    setMemoryLoading(true)
    setMemorySearched(true)
    try {
      const data = await api.emerge({ query: q, top_k: 20 })
      const hits: EmergeHit[] = data?.hits ?? data?.results ?? []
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

  const chatMode: 'chat' | 'project' = activeId
    ? (convMeta?.mode === 'project' ? 'project' : 'chat')
    : draftMode
  const projectId = activeId ? (convMeta?.project_id || '') : draftProjectId

  async function handleChatModeChange(mode: 'chat' | 'project') {
    if (!activeId) {
      setDraftMode(mode)
      return
    }
    try {
      const conv = await api.patchConversation(activeId, { mode })
      setConvMeta(prev => prev
        ? { ...prev, mode: conv.mode === 'project' ? 'project' : 'chat', project_id: conv.project_id || prev.project_id || '' }
        : prev)
    } catch (e: unknown) {
      toast.error(e instanceof Error ? e.message : t('common.saveFailed'))
    }
  }

  async function handleProjectBind(nextId: string) {
    if (!activeId) {
      setDraftProjectId(nextId)
      if (nextId) setDraftMode('project')
      return
    }
    try {
      const conv = await api.patchConversation(activeId, {
        mode: 'project',
        project_id: nextId,
      })
      setConvMeta(prev => prev
        ? { ...prev, mode: 'project', project_id: conv.project_id || nextId }
        : prev)
    } catch (e: unknown) {
      toast.error(e instanceof Error ? e.message : t('common.saveFailed'))
    }
  }

  async function handleProjectCreate(path: string) {
    try {
      const created = await api.createProject({ path })
      await queryClient.invalidateQueries({ queryKey: queryKeys.projects })
      await handleProjectBind(created.id)
    } catch (e: unknown) {
      toast.error(e instanceof Error ? e.message : t('common.saveFailed'))
      throw e
    }
  }

  function startRename(c: import('../lib/api').ConversationSummary, e: React.MouseEvent) {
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

  useEffect(() => {
    if (!moreOpen && !newMenuOpen) return
    const close = (e: MouseEvent) => {
      if (moreOpen && moreRef.current && !moreRef.current.contains(e.target as Node)) {
        setMoreOpen(false)
      }
      if (newMenuOpen && newMenuRef.current && !newMenuRef.current.contains(e.target as Node)) {
        setNewMenuOpen(false)
      }
    }
    document.addEventListener('mousedown', close)
    return () => document.removeEventListener('mousedown', close)
  }, [moreOpen, newMenuOpen])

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

      <aside className={`chat-rail${isMobile ? ' chat-rail--drawer' : ''}${isMobile && mobileRailOpen ? ' open' : ''}`}>
        <div className="chat-rail-icons">
          <div className="chat-rail-new-wrap" ref={newMenuRef}>
            <button
              className={`chat-rail-btn${newMenuOpen ? ' active' : ''}`}
              title={t('chat.newConversation')}
              aria-expanded={newMenuOpen}
              aria-haspopup="menu"
              onClick={toggleNewMenu}
            >
              <IconPlus />
            </button>
            {newMenuOpen && (
              <div className="chat-more-menu chat-new-menu" role="menu">
                <button type="button" role="menuitem" onClick={() => { handleNewChat(null); setNewMenuOpen(false) }}>
                  {t('chat.blankNew')}
                </button>
                <button type="button" role="menuitem" onClick={() => { openPersonaDrawer(); setNewMenuOpen(false) }}>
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
              onClick={toggleMoreMenu}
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

      <MemoryDrawer
        open={drawerOpen}
        mode={drawerMode}
        isMobile={isMobile}
        conversationList={{
          conversations,
          loadingList,
          activeId,
          drawerSearch,
          renameId,
          renameValue,
          confirmDeleteId,
          groupLabel,
          formatConvTime,
          onDrawerSearchChange: setDrawerSearch,
          onDrawerSearchSubmit: () => { void handleDrawerSearch() },
          onSelectConversation: id => { setActiveId(id); closeDrawer() },
          onStartRename: startRename,
          onRenameValueChange: setRenameValue,
          onCommitRename: id => { void commitRename(id) },
          onCancelRename: () => setRenameId(null),
          onConfirmDelete: id => { void handleDelete(id) },
          onCancelDelete: () => setConfirmDeleteId(null),
          onRequestDelete: setConfirmDeleteId,
        }}
        memoryQuery={memoryQuery}
        memoryLoading={memoryLoading}
        memorySearched={memorySearched}
        memoryResults={memoryResults}
        draftGroupId={draftGroupId}
        onClose={closeDrawer}
        onMemoryQueryChange={setMemoryQuery}
        onMemorySearch={() => { void handleMemorySearch() }}
        onSelectMemoryHit={hit => { onSelectMemory?.(hit); closeDrawer() }}
        onImported={handleMemoryImported}
        onGroupBind={handleGroupBind}
      />

      <MessageStream
        messages={messages}
        setMessages={setMessages}
        settings={settings}
        persistSettings={next => { void persistSettings(next) }}
        conversationId={activeId}
        convMeta={convMeta}
        seedPhaseActive={seedPhaseActive}
        effectiveGroupId={effectiveGroupId}
        usingDefaultGroup={usingDefaultGroup}
        scopeLocked={scopeLocked}
        showExplicitImport={showExplicitImport}
        groupLabel={groupLabel}
        chatMode={chatMode}
        projectId={projectId}
        projects={projects}
        onChatModeChange={mode => { void handleChatModeChange(mode) }}
        onProjectBind={id => { void handleProjectBind(id) }}
        onProjectCreate={handleProjectCreate}
        error={error}
        setError={setError}
        ensureConversationId={ensureConversationId}
        loadList={() => loadList()}
        loadConversation={reloadConversationAfterStream}
        onStreamSettled={settleStream}
        onSelectMemory={onSelectMemory}
        onCardDetail={setCardDetailId}
        onOpenImportDrawer={openImportDrawer}
        onOpenGroupBind={openGroupBind}
        onCancelMemoryScope={() => { void cancelMemoryScope() }}
        onOpenGroupDetail={onGroupDetail}
        onOpenConflict={conflicts => {
          if (activeId) onOpenConflict?.(conflicts, activeId)
        }}
      />

      {cardDetailId && (
        <MemoryCardDetail
          cardId={cardDetailId}
          onClose={() => setCardDetailId(null)}
        />
      )}
    </div>
  )
}
