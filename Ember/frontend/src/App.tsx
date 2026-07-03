import { useState, useEffect, useCallback } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { auth, api, mapMemoryToBucketMeta } from './lib/api'
import type { BucketMeta } from './lib/api'
import { memoryDetailToBucketMeta, queryKeys, useBucketsQuery } from './lib/queries'
import { DashboardAuthGate } from './components/DashboardAuthGate'
import { HomePage } from './components/HomePage'
import { ChatPage } from './components/ChatPage'
import { MemoriesPage } from './components/MemoriesPage'
import { SearchPage } from './components/SearchPage'
import { NetworkPage } from './components/NetworkPage'
import { ReviewPage } from './components/ReviewPage'
import { ConfigPage } from './components/ConfigPage'
import { TestPage } from './components/TestPage'
import { MemoryDetail } from './components/MemoryDetailPanel'
import { ThemeToggle } from './components/ThemeToggle'
import { LanguageToggle } from './components/LanguageToggle'
import { UiStyleSwitcher } from './components/UiStyleSwitcher'
import { getInitialUiStyle, type UiStyleId } from './lib/uiStyle'
import { useIsMobile } from './lib/useIsMobile'
import { useT } from './contexts/LanguageContext'

type Page = 'home' | 'chat' | 'memories' | 'search' | 'network' | 'review' | 'config' | 'test'

const NAV_KEYS: { key: Page; labelKey: string; test?: boolean }[] = [
  { key: 'home',     labelKey: 'nav.home' },
  { key: 'chat',     labelKey: 'nav.chat' },
  { key: 'memories', labelKey: 'nav.memories' },
  { key: 'search',   labelKey: 'nav.search' },
  { key: 'network',  labelKey: 'nav.network' },
  { key: 'review',   labelKey: 'nav.review' },
  { key: 'config',   labelKey: 'nav.config' },
  { key: 'test',     labelKey: 'nav.test', test: true },
]

const BOTTOM_TAB_KEYS: Page[] = ['home', 'chat', 'memories', 'network']
const MENU_NAV_KEYS: Page[] = ['search', 'review', 'config', ...(import.meta.env.DEV ? (['test'] as Page[]) : [])]

const IS_DEV = import.meta.env.DEV
const VISIBLE_NAV = NAV_KEYS.filter(item => !item.test || IS_DEV)
const BOTTOM_TABS = NAV_KEYS.filter(item => BOTTOM_TAB_KEYS.includes(item.key))
const MENU_NAV = NAV_KEYS.filter(item => MENU_NAV_KEYS.includes(item.key))

function NavBottomIcon({ tab }: { tab: (typeof BOTTOM_TAB_KEYS)[number] }) {
  const svgProps = { width: 25, height: 25, viewBox: '0 0 20 20', fill: 'none' as const, 'aria-hidden': true as const }
  switch (tab) {
    case 'home':
      return (
        <svg {...svgProps}>
          <path
            d="M4 8.5 10 3.5l6 5V16a1.5 1.5 0 0 1-1.5 1.5H5.5A1.5 1.5 0 0 1 4 16V8.5Z"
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
    case 'memories':
      return (
        <svg {...svgProps}>
          <path
            d="M5 4.5h10v11H5V4.5Z"
            stroke="currentColor"
            strokeWidth="1.35"
            strokeLinejoin="round"
          />
          <path d="M8 4.5V3.5a1 1 0 0 1 1-1h2a1 1 0 0 1 1 1v1" stroke="currentColor" strokeWidth="1.35" strokeLinecap="round" />
          <path d="M8 9h4M8 12h4" stroke="currentColor" strokeWidth="1.35" strokeLinecap="round" />
        </svg>
      )
    case 'network':
      return (
        <svg {...svgProps}>
          <circle cx="6" cy="6" r="2.25" stroke="currentColor" strokeWidth="1.35" />
          <circle cx="14" cy="6" r="2.25" stroke="currentColor" strokeWidth="1.35" />
          <circle cx="10" cy="14" r="2.25" stroke="currentColor" strokeWidth="1.35" />
          <path d="M7.6 7.6 8.4 12M12.4 12l.8-4.4M8.1 7.8h3.8" stroke="currentColor" strokeWidth="1.2" strokeLinecap="round" />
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
  const [authed,        setAuthed]        = useState<boolean | null>(null)
  const [connectFailed, setConnectFailed] = useState(false)
  const [setupNeeded,   setSetupNeeded]   = useState(false)
  const [page,        setPage]        = useState<Page>('home')
  const [selected,    setSelected]    = useState<BucketMeta | null>(null)
  const [navOpen,     setNavOpen]     = useState(false)
  const [uiStyle,     setUiStyle]     = useState<UiStyleId>(getInitialUiStyle)

  const { data: buckets = [], isLoading: loading } = useBucketsQuery(authed === true)

  const checkAuth = useCallback(() => {
    setConnectFailed(false)
    setAuthed(null)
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
    queryClient.invalidateQueries({ queryKey: queryKeys.buckets })
  }, [queryClient])

  const showDetail = useCallback((item: Partial<BucketMeta> & { id: string }) => {
    const existing = buckets.find(b => b.id === item.id)
    setSelected(existing ?? {
      id: item.id,
      name: item.name,
      source_type: item.source_type || item.type || 'dynamic',
      type: item.type || 'dynamic',
      created_at: item.created_at || new Date().toISOString(),
      last_accessed: item.last_accessed ?? null,
      importance: item.importance ?? 0.5,
      valence: item.valence ?? 0.5,
      arousal: item.arousal ?? 0.3,
      tags: item.tags ?? [],
      pinned: item.pinned ?? false,
      resolved: item.resolved ?? false,
      content_preview: item.content_preview,
      content: item.content,
      domain: item.domain,
    })
  }, [buckets])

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

  const goToPage = useCallback((key: Page) => {
    setPage(key)
    setNavOpen(false)
  }, [])

  useEffect(() => {
    if (!IS_DEV && page === 'test') setPage('home')
  }, [page])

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
        <span className="nav-brand">
          {t('nav.brand')}
          {IS_DEV && (
            <span
              style={{ fontSize: '0.55em', letterSpacing: '1px', color: '#f59e0b', marginLeft: '0.35em' }}
              aria-label="Live reload probe"
            >
              live
            </span>
          )}
        </span>
        {!isMobile && (
          <div className={`nav-tabs${navOpen ? ' nav-tabs-open' : ''}`}>
            {VISIBLE_NAV.map(item => (
              <div
                key={item.key}
                className={`nav-tab${item.test ? ' nav-test nav-tab-test' : ''}${page === item.key ? ' active' : ''}`}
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
            {uiStyle === '1' && <ThemeToggle />}
            <UiStyleSwitcher style={uiStyle} onStyleChange={setUiStyle} />
            <button
              type="button"
              className={`nav-icon-btn${navOpen ? ' active' : ''}`}
              title={t('nav.menu')}
              aria-label={t('nav.openMenu')}
              onClick={() => setNavOpen(o => !o)}
            >
              ≡
            </button>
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
            {MENU_NAV.map(item => (
              <button
                key={item.key}
                type="button"
                role="menuitem"
                className={`nav-menu-item${item.test ? ' nav-menu-item-test' : ''}${page === item.key ? ' active' : ''}`}
                onClick={() => goToPage(item.key)}
              >
                {t(item.labelKey)}
              </button>
            ))}
            <div className="nav-menu-actions">
              <LanguageToggle />
              {uiStyle === '1' && <ThemeToggle />}
              <UiStyleSwitcher style={uiStyle} onStyleChange={setUiStyle} menuInline />
            </div>
          </div>
        </>
      )}

      {isMobile && (
        <nav className="nav-bottom-bar" aria-label={t('nav.menu')}>
          {BOTTOM_TABS.map(item => (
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

      {page === 'home'     && <HomePage onEnterChat={() => setPage('chat')} />}
      {page === 'chat'     && <ChatPage onSelectMemory={showDetail} />}
      {page === 'memories' && (
        <MemoriesPage buckets={buckets} loading={loading} onSelect={showDetail} />
      )}
      {page === 'search'  && <SearchPage onSelect={showDetail} />}
      {page === 'network' && <NetworkPage onSelect={showDetail} buckets={buckets} />}
      {page === 'review'  && <ReviewPage onSelect={showDetail} />}
      {page === 'config'  && <ConfigPage />}
      {page === 'test'    && <TestPage />}

      {selected && (
        <MemoryDetail
          bucket={selected}
          onClose={() => setSelected(null)}
          onNavigate={id => {
            const b = buckets.find(x => x.id === id)
            if (b) setSelected(b)
            else {
              queryClient
                .fetchQuery({
                  queryKey: queryKeys.memory(id),
                  queryFn: () => api.getMemory(id),
                })
                .then(d => showDetail(mapMemoryToBucketMeta(memoryDetailToBucketMeta(d))))
                .catch(e => toast.error(e instanceof Error ? e.message : t('common.loadFailed')))
            }
          }}
          onUpdated={loadMemories}
        />
      )}
    </>
  )
}
