import { useState, useEffect, useCallback } from 'react'
import { auth, api } from './lib/api'
import type { BucketMeta } from './lib/api'
import { DashboardAuthGate } from './components/DashboardAuthGate'
import { HomePage } from './components/HomePage'
import { ChatPage, type ChatBoot } from './components/ChatPage'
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

const IS_DEV = import.meta.env.DEV
const VISIBLE_NAV = NAV_KEYS.filter(item => !item.test || IS_DEV)

export default function App() {
  const { t } = useT()
  const [authed,      setAuthed]      = useState<boolean | null>(null)
  const [setupNeeded, setSetupNeeded] = useState(false)
  const [page,        setPage]        = useState<Page>('home')
  const [buckets,     setBuckets]     = useState<BucketMeta[]>([])
  const [loading,     setLoading]     = useState(false)
  const [selected,    setSelected]    = useState<BucketMeta | null>(null)
  const [navOpen,     setNavOpen]     = useState(false)
  const [chatBoot,    setChatBoot]    = useState<ChatBoot | null>(null)
  const [vaultGroupId, setVaultGroupId] = useState<string | null>(null)
  const [uiStyle,     setUiStyle]     = useState<UiStyleId>(getInitialUiStyle)

  useEffect(() => {
    auth.status()
      .then(s => { setAuthed(s.authenticated); setSetupNeeded(s.setup_needed) })
      .catch(() => setAuthed(true))
  }, [])

  useEffect(() => {
    if (authed && page === 'memories' && buckets.length === 0) loadMemories()
  }, [authed, page])

  const loadMemories = useCallback(async () => {
    setLoading(true)
    const data = await api.buckets()
    setBuckets(data)
    setLoading(false)
  }, [])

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
    const handler = (e: KeyboardEvent) => { if (e.key === 'Escape') setSelected(null) }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [])

  useEffect(() => {
    if (!IS_DEV && page === 'test') setPage('home')
  }, [page])

  if (authed === null) return null

  if (!authed) {
    return <DashboardAuthGate setupNeeded={setupNeeded} onAuth={() => setAuthed(true)} />
  }

  return (
    <>
      <nav className="nav-root">
        <span className="nav-brand">{t('nav.brand')}</span>
        <div className={`nav-tabs${navOpen ? ' nav-tabs-open' : ''}`}>
          {VISIBLE_NAV.map(item => (
            <div
              key={item.key}
              className={`nav-tab${item.test ? ' nav-test nav-tab-test' : ''}${page === item.key ? ' active' : ''}`}
              onClick={() => { setPage(item.key); setNavOpen(false) }}
            >
              {t(item.labelKey)}
            </div>
          ))}
        </div>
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
      </nav>

      {page === 'home'     && <HomePage onEnterChat={() => setPage('chat')} />}
      {page === 'chat'     && (
        <ChatPage
          onSelectMemory={showDetail}
          boot={chatBoot}
          onBootConsumed={() => setChatBoot(null)}
        />
      )}
      {page === 'memories' && (
        <MemoriesPage
          buckets={buckets}
          loading={loading}
          onSelect={showDetail}
          vaultGroupId={vaultGroupId}
          onClearVaultGroup={() => setVaultGroupId(null)}
        />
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
            else api.getMemory(id).then(d => showDetail({ ...d })).catch(() => {})
          }}
          onUpdated={loadMemories}
        />
      )}
    </>
  )
}
