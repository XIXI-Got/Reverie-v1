import { useRef, useEffect } from 'react'
import type { EmergeHit } from '../../lib/api'
import { useT } from '../../contexts/LanguageContext'
import { ChatGroupBindPanel } from '../ChatGroupBindPanel'
import { ConversationList } from './ConversationList'
import { ImportPanel } from './ImportPanel'
import { ChatPersonaImportPanel } from '../ChatPersonaImportPanel'
import type { ConversationListProps } from './ConversationList'

export type DrawerMode = 'conversations' | 'memories' | 'import' | 'persona' | 'group'

export type MemoryDrawerProps = {
  open: boolean
  mode: DrawerMode
  isMobile: boolean
  conversationList: ConversationListProps
  memoryQuery: string
  memoryLoading: boolean
  memorySearched: boolean
  memoryResults: EmergeHit[]
  draftGroupId: string | null
  onClose: () => void
  onMemoryQueryChange: (value: string) => void
  onMemorySearch: () => void
  onSelectMemoryHit: (hit: EmergeHit) => void
  onImported: (groupId: string, label: string) => void
  onGroupBind: (groupId: string, label: string) => void
}

export function MemoryDrawer({
  open,
  mode,
  isMobile,
  conversationList,
  memoryQuery,
  memoryLoading,
  memorySearched,
  memoryResults,
  draftGroupId,
  onClose,
  onMemoryQueryChange,
  onMemorySearch,
  onSelectMemoryHit,
  onImported,
  onGroupBind,
}: MemoryDrawerProps) {
  const { t } = useT()
  const memorySearchRef = useRef<HTMLInputElement>(null)
  const drawerSearchRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    if (!open) return
    const ref = mode === 'memories' ? memorySearchRef : drawerSearchRef
    ref.current?.focus()
  }, [open, mode])

  return (
    <>
      <div
        className={`chat-drawer-backdrop${open ? ' visible' : ''}`}
        onClick={onClose}
        aria-hidden={!open}
      />
      <div
        className={`chat-drawer${open ? ' open' : ''}${isMobile ? ' chat-drawer--from-right' : ''}`}
        aria-hidden={!open}
      >
        {mode === 'conversations' ? (
          <ConversationList
            {...conversationList}
            drawerSearchRef={drawerSearchRef}
          />
        ) : mode === 'memories' ? (
          <>
            <div className="chat-drawer-title">{t('chat.searchMemoryTitle')}</div>
            <input
              ref={memorySearchRef}
              className="chat-drawer-search"
              placeholder={t('chat.searchPlaceholder')}
              value={memoryQuery}
              onChange={e => onMemoryQueryChange(e.target.value)}
              onKeyDown={e => { if (e.key === 'Enter') onMemorySearch() }}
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
                  onClick={() => onSelectMemoryHit(r)}
                >
                  <span className="chat-drawer-memory-rank">{i + 1}</span>
                  <div className="chat-drawer-item-body">
                    <div className="chat-drawer-item-title">{r.name || r.id}</div>
                    {r.content_preview && (
                      <div className="chat-drawer-memory-preview">{r.content_preview}</div>
                    )}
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
        ) : mode === 'import' ? (
          <ImportPanel onClose={onClose} onImported={onImported} />
        ) : mode === 'persona' ? (
          <ChatPersonaImportPanel onClose={onClose} onReady={onImported} />
        ) : mode === 'group' ? (
          <ChatGroupBindPanel
            value={draftGroupId}
            onConfirm={onGroupBind}
            onClose={onClose}
          />
        ) : null}
      </div>
    </>
  )
}
