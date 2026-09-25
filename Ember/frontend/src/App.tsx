import { useState, useEffect, useCallback } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { auth, api, mapMemoryToMemoryListItem, type MemoryListItem, type ConflictReportEntry } from './lib/api'
import { memoryDetailToListRaw, queryKeys, useMemoriesQuery } from './lib/queries'
import { DashboardAuthGate } from './components/DashboardAuthGate'
import { HomePage } from './components/HomePage'
import { ChatPage } from './components/ChatPage'
import { VersionLogPage } from './components/VersionLogPage'
import { MemoryHubPage, type MemoryHubTab } from './components/MemoryHubPage'
import { ImportPage } from './components/ImportPage'
import { ConfigPage } from './components/ConfigPage'
import { MemoryDetail } from './components/MemoryDetailPanel'
import { ConflictConfirmPanel } from './components/ConflictConfirmPanel'
import { AppearanceSettings } from './components/AppearanceSettings'
import { LanguageToggle } from './components/LanguageToggle'
import { getInitialUiStyle, type UiStyleId } from './lib/uiStyle'
import { useIsMobile } from './lib/useIsMobile'
import { useT } from './contexts/LanguageContext'

type Page = 'home' | 'chat' | 'logs' | 'memory' | 'import' | 'config'

const NAV_KEYS: { key: Page; labelKey: string }[] = [
  { key: 'home', labelKey: 'nav.home' },
  { key: 'chat', labelKey: 'nav.chat' },
  { key: 'logs', labelKey: 'nav.logs' },
  { key: 'memory', labelKey: 'nav.memories' },
  { key: 'import', labelKey: 'nav.import' },
  { key: 'config', labelKey: 'nav.config' },
]

const LEGACY_REDIRECT: Record<string, { page: Page; memoryTab?: MemoryHubTab }> = {
  memories: { page: 'memory', memoryTab: 'vault' },
  browse: { page: 'config' },
  search: { page: 'memory', memoryTab: 'search' },
  network: { page: 'memory', memoryTab: 'network' },
  review: { page: 'memory', memoryTab: 'vault' },
  test: { page: 'config' },
}

function NavBottomIcon({ tab }: { tab: Page }) {
  const svgProps = { width: 25, height: 25, viewBox: '0 0 20 20', fill: 'none' as const, 'aria-hidden': true as const }
  switch (tab) {
    case 'home':
      return (
        <svg {...svgProps}>
          <path
            d="M3.5 9.5 10 3.5l6.5 6V16a1 1 0 0 1-1 1h-3.5v-4.5H8V17H4.5a1 1 0 0 1-1-1V9.5Z"
            stroke="currentColor"
            strokeWidth="1.35"
            strokeLinejoin="round"
          />
        </svg>
      )
    case 'chat':
      return (
        <svg {...svgProps}>
          <path
            d="M4 5.5h12a1.5 1.5 0 0 1 1.5 1.5v5.5a1.5 1.5 0 0 1-1.5 1.5H9l-3.5 3v-3.5H4a1.5 1.5 0 0 1-1.5-1.5V7a1.5 1.5 0 0 1 1.5-1.5Z"
            stroke="currentColor"
            strokeWidth="1.35"
            strokeLinejoin="round"
          />
        </svg>
      )
    case 'logs':
      return (
        <svg {...svgProps}>
          <path d="M5 3.5h10v13H5V3.5Z" stroke="currentColor" strokeWidth="1.35" strokeLinejoin="round" />
          <path d="M7.5 7h5M7.5 10h5M7.5 13h3" stroke="currentColor" strokeWidth="1.35" strokeLinecap="round" />
        </svg>
      )
    case 'memory':
      return (
        <svg {...svgProps}>
          <path d="M5 4.5h10v11H5V4.5Z" stroke="currentColor" strokeWidth="1.35" strokeLinejoin="round" />
          <path d="M8 4.5V3.5a1 1 0 0 1 1-1h2a1 1 0 0 1 1 1v1" stroke="currentColor" strokeWidth="1.35" strokeLinecap="round" />
          <path d="M8 9h4M8 12h4" stroke="currentColor" strokeWidth="1.35" strokeLinecap="round" />
        </svg>
      )
    case 'import':
      return (
        <svg {...svgProps}>
          <path d="M9 3v8M6 8l3 3 3-3" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
          <path d="M4 14h10" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
        </svg>
      )
    case 'config':
      return (
        <svg {...svgProps}>
          <circle cx="10" cy="10" r="2.5" stroke="currentColor" strokeWidth="1.35" />
          <path
            d="M10 2.5v2M10 15.5v2M2.5 10h2M15.5 10h2M4.8 4.8l1.4 1.4M13.8 13.8l1.4 1.4M4.8 15.2l1.4-1.4M13.8 6.2l1.4-1.4"
            stroke="currentColor"
            strokeWidth="1.2"
            strokeLinecap="round"
          />
        </svg>
      )
    default:
      return null
  }
}

export default function App() {
  const { t } = useT()
  const isMobile = useIsMobile()
  const queryClient = useQueryClient()
  const [authed, setAuthed] = useState<boolean | null>(null)
  const [connectFailed, setConnectFailed] = useState(false)
  const [setupNeeded, setSetupNeeded] = useState(false)
  const [page, setPage] = useState<Page>('home')
  const [memoryTab, setMemoryTab] = useState<MemoryHubTab>('vault')
  const [selected, setSelected] = useState<MemoryListItem | null>(null)
  const [chatConflicts, setChatConflicts] = useState<ConflictReportEntry[] | null>(null)
  const [chatSessionId, setChatSessionId] = useState('')
  const [navOpen, setNavOpen] = useState(false)
  const [uiStyle, setUiStyle] = useState<UiStyleId>(getInitialUiStyle)

  const { data: memories = [], isLoading: loading } = useMemoriesQuery(authed === true)

  const checkAuth = useCallback(() => {
    setConnectFailed(false)
    auth.status()
      .then(s => {
        setAuthed(s.authenticated)
        setSetupNeeded(s.setup_needed)
        setConnectFailed(false)
      })
      .catch(() => {
        setAuthed(false)
        setConnectFailed(true)
      })
  }, [])

  useEffect(() => {
    checkAuth()
  }, [checkAuth])

  const loadMemories = useCallback(() => {
    queryClient.invalidateQueries({ queryKey: queryKeys.memories })
  }, [queryClient])

  const showDetail = useCallback((item: Partial<MemoryListItem> & { id: string }) => {
    const existing = memories.find(b => b.id === item.id)
    setSelected(existing ?? {
      id: item.id,
      title: item.title || item.name,
      name: item.title || item.name,
      source_type: item.source_type || item.type || 'dynamic',
      type: item.type || 'dynamic',
      category: item.category,
      chain_id: item.chain_id,
      created_at: item.created_at || new Date().toISOString(),
      last_accessed: item.last_accessed ?? null,
      importance: item.importance ?? 0.5,
      topic_labels: item.topic_labels ?? [],
      pinned: item.pinned ?? false,
      content_preview: item.content_preview,
      content: item.content,
    })
  }, [memories])

  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setSelected(null)
        setNavOpen(false)
      }
    }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [])

  const goToPage = useCallback((key: string) => {
    const mapped = LEGACY_REDIRECT[key] ?? { page: key as Page }
    setPage(mapped.page)
    if (mapped.memoryTab) setMemoryTab(mapped.memoryTab)
    setNavOpen(false)
  }, [])

  if (authed === null) return null

  if (!authed) {
    if (connectFailed) {
      return <DashboardAuthGate connectFailed onRetry={checkAuth} />
    }
    return <DashboardAuthGate setupNeeded={setupNeeded} onAuth={() => setAuthed(true)} />
  }

  return (
    <>
      <nav className={`nav-root${isMobile ? ' nav-root--mobile' : ''}`}>
        <span className="nav-brand">{t('nav.brand')}</span>
        {!isMobile && (
          <div className={`nav-tabs${navOpen ? ' nav-tabs-open' : ''}`}>
            {NAV_KEYS.map(item => (
              <div
                key={item.key}
                className={`nav-tab${page === item.key ? ' active' : ''}`}
                onClick={() => goToPage(item.key)}
              >
                {t(item.labelKey)}
              </div>
            ))}
          </div>
        )}
        {isMobile ? (
          <button
            type="button"
            className={`nav-icon-btn nav-icon-btn--mobile${navOpen ? ' active' : ''}`}
            title={t('nav.menu')}
            aria-label={t('nav.openMenu')}
            aria-expanded={navOpen}
            onClick={() => setNavOpen(o => !o)}
          >
            ≡
          </button>
        ) : (
          <div className="nav-right">
            <LanguageToggle />
            <AppearanceSettings style={uiStyle} onStyleChange={setUiStyle} />
          </div>
        )}
      </nav>

      {isMobile && navOpen && (
        <>
          <button
            type="button"
            className="nav-menu-backdrop"
            aria-label={t('nav.closeMenu')}
            onClick={() => setNavOpen(false)}
          />
          <div className="nav-menu-panel" role="menu">
            {NAV_KEYS.map(item => (
              <button
                key={item.key}
                type="button"
                role="menuitem"
                className={`nav-menu-item${page === item.key ? ' active' : ''}`}
                onClick={() => goToPage(item.key)}
              >
                {t(item.labelKey)}
              </button>
            ))}
            <div className="nav-menu-actions">
              <LanguageToggle />
              <AppearanceSettings style={uiStyle} onStyleChange={setUiStyle} inline />
            </div>
          </div>
        </>
      )}

      {isMobile && (
        <nav className="nav-bottom-bar" aria-label={t('nav.menu')}>
          {NAV_KEYS.map(item => (
            <button
              key={item.key}
              type="button"
              className={`nav-bottom-tab${page === item.key ? ' active' : ''}`}
              aria-current={page === item.key ? 'page' : undefined}
              onClick={() => goToPage(item.key)}
            >
              <span className="nav-bottom-tab-icon">
                <NavBottomIcon tab={item.key} />
              </span>
              <span className="nav-bottom-tab-label">{t(item.labelKey)}</span>
            </button>
          ))}
        </nav>
      )}

      {page === 'home' && (
        <HomePage onEnterChat={() => goToPage('chat')} />
      )}
      {page === 'chat' && (
        <ChatPage
          onSelectMemory={showDetail}
          onOpenConflict={(conflicts, sessionId) => {
            setChatConflicts(conflicts)
            setChatSessionId(sessionId)
            setSelected(null)
          }}
          onGroupDetail={() => {
            setPage('memory')
            setMemoryTab('vault')
          }}
        />
      )}
      {page === 'logs' && <VersionLogPage />}
      {page === 'memory' && (
        <MemoryHubPage
          initialTab={memoryTab}
          memories={memories}
          loading={loading}
        />
      )}
      {page === 'import' && <ImportPage />}
      {page === 'config' && <ConfigPage />}

      {page === 'chat' && selected && (
        <MemoryDetail
          memory={selected}
          onClose={() => setSelected(null)}
          onNavigate={id => {
            const b = memories.find(x => x.id === id)
            if (b) setSelected(b)
            else {
              queryClient
                .fetchQuery({
                  queryKey: queryKeys.memory(id),
                  queryFn: () => api.getMemory(id),
                })
                .then(d => showDetail(mapMemoryToMemoryListItem(memoryDetailToListRaw(d))))
                .catch(e => toast.error(e instanceof Error ? e.message : t('common.loadFailed')))
            }
          }}
          onUpdated={loadMemories}
        />
      )}

      {page === 'chat' && chatConflicts && chatConflicts.length > 0 && (
        <aside className="chat-conflict-sidebar memory-detail-sidebar">
          <div className="memory-detail-sidebar-inner conflict-sidebar-inner">
            <ConflictConfirmPanel
              conflicts={chatConflicts}
              sessionId={chatSessionId}
              onClose={() => setChatConflicts(null)}
              onCardSelect={id => {
                setChatConflicts(null)
                showDetail({ id })
              }}
              onConfirmed={() => setChatConflicts(null)}
            />
          </div>
        </aside>
      )}
    </>
  )
}
