import { useState, useEffect, useRef, useCallback, useMemo } from 'react'
import {
  api,
  type BreathHit,
  type ChatAttachment,
  type ChatMessage,
  type ChatSettings,
  type ConversationDetail,
  type MemoryRef,
} from '../../lib/api'
import { parseCardIdFromMemoryRef } from '../../lib/memoryCardRef'
import { ChatMarkdown } from '../ChatMarkdown'
import { useT } from '../../contexts/LanguageContext'
import { useIsMobile } from '../../lib/useIsMobile'
import { IconPlus } from './chatIcons'
import { parseThinkingStream, useChatStream } from './useChatStream'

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

export type MessageStreamProps = {
  messages: ChatMessage[]
  setMessages: React.Dispatch<React.SetStateAction<ChatMessage[]>>
  settings: ChatSettings
  persistSettings: (next: ChatSettings) => void
  convMeta: Pick<
    ConversationDetail,
    'seeded_card_ids' | 'seeded_segment_groups' | 'seed_injected_index' | 'title' | 'memory_scope'
  > | null
  seedPhaseActive: boolean
  effectiveGroupId: string | null
  usingDefaultGroup: boolean
  scopeLocked: boolean
  showExplicitImport: boolean
  groupLabel: (id: string | null | undefined) => string
  error: string
  setError: (msg: string) => void
  ensureConversationId: () => Promise<string>
  loadList: () => Promise<void>
  loadConversation: (id: string) => Promise<void>
  onSelectMemory?: (item: BreathHit) => void
  onCardDetail: (cardId: string) => void
  onOpenImportDrawer: () => void
  onOpenGroupBind: () => void
  onCancelMemoryScope: () => void
}

export function MessageStream({
  messages,
  setMessages,
  settings,
  persistSettings,
  convMeta,
  seedPhaseActive,
  effectiveGroupId,
  usingDefaultGroup,
  scopeLocked,
  showExplicitImport,
  groupLabel,
  error,
  setError,
  ensureConversationId,
  loadList,
  loadConversation,
  onSelectMemory,
  onCardDetail,
  onOpenImportDrawer,
  onOpenGroupBind,
  onCancelMemoryScope,
}: MessageStreamProps) {
  const { t } = useT()
  const isMobile = useIsMobile()

  const [input, setInput] = useState('')
  const [streaming, setStreaming] = useState(false)
  const [streamBuf, setStreamBuf] = useState('')
  const [streamReasoning, setStreamReasoning] = useState('')
  const [streamTools, setStreamTools] = useState<Array<{ name: string; result: string }>>([])
  const [memoryRefs, setMemoryRefs] = useState<MemoryRef[]>([])
  const [pendingAttachments, setPendingAttachments] = useState<ChatAttachment[]>([])
  const [uploading, setUploading] = useState(false)
  const [settingsOpen, setSettingsOpen] = useState(false)

  const bottomRef = useRef<HTMLDivElement>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)
  const settingsRef = useRef<HTMLDivElement>(null)
  const textareaRef = useRef<HTMLTextAreaElement>(null)

  const streamHandlers = useMemo(() => ({
    onReset: () => {
      setStreamBuf('')
      setStreamReasoning('')
      setStreamTools([])
      setMemoryRefs([])
    },
    onToken: setStreamBuf,
    onReasoning: setStreamReasoning,
    onTool: (tool: { name: string; result: string }) => {
      setStreamTools(prev => [...prev, tool])
    },
    onMemory: setMemoryRefs,
  }), [])

  const { send, cancelStream } = useChatStream({
    settings,
    seedPhaseActive,
    ensureConversationId,
    onUserMessage: msg => setMessages(prev => [...prev, msg]),
    onAssistantMessage: msg => setMessages(prev => [...prev, msg]),
    onReloadList: () => { void loadList() },
    onReloadConversation: id => { void loadConversation(id) },
    onError: setError,
    onStreamingChange: setStreaming,
    streamHandlers,
    t,
  })

  const streamTagParsed = settings.show_thinking ? parseThinkingStream(streamBuf) : null
  const streamDisplay = settings.show_thinking
    ? {
        thinking: streamReasoning || streamTagParsed?.thinking || '',
        content: streamReasoning ? streamBuf : (streamTagParsed?.content || streamBuf),
      }
    : { thinking: '', content: streamBuf }

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, streamBuf])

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
    const el = textareaRef.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`
  }, [input])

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
    if ((!text && attachIds.length === 0) || streaming) return
    setInput('')
    const sentAttachments = [...pendingAttachments]
    setPendingAttachments([])
    await send(text, sentAttachments, attachIds)
  }

  return (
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
                    <div className="chat-settings-label chat-settings-muted">{t('chat.conversationMode')}</div>
                    <div className="chat-settings-item chat-settings-muted">{t('chat.projectChatMode')}</div>
                  </div>
                )}
              </div>
              {streaming ? (
                <button className="chat-send-btn chat-cancel-btn" onClick={cancelStream}>{t('chat.cancelSend')}</button>
              ) : (
                <button
                  className="chat-send-btn"
                  onClick={() => { void handleSend() }}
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
  )
}
