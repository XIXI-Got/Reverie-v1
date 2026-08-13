import { useEffect, useState, useCallback } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { api, mapMemoryToBucketMeta, type BucketMeta } from '../lib/api'
import { memoryDetailToBucketMeta, queryKeys } from '../lib/queries'
import { MemoriesPage } from './MemoriesPage'
import { SearchPage } from './SearchPage'
import { NetworkPage } from './NetworkPage'
import { ReviewPage } from './ReviewPage'
import { MemoryDetail } from './MemoryDetailPanel'
import { MemoryCardDetail } from './MemoryCardDetail'
import { ConflictConfirmPanel } from './ConflictConfirmPanel'
import { useT } from '../contexts/LanguageContext'
import type { ConflictReportEntry } from '../lib/api'

export type MemoryHubTab = 'vault' | 'search' | 'network' | 'review'

const TAB_KEYS: MemoryHubTab[] = ['vault', 'search', 'network', 'review']

type SidebarView =
  | { kind: 'memory'; bucket: BucketMeta; fromNetwork?: boolean }
  | { kind: 'card'; cardId: string }
  | { kind: 'conflict'; conflicts: ConflictReportEntry[]; sessionId: string }
  | null

function isCardNode(id: string, type?: string) {
  return type === 'card' || id.startsWith('card_')
}

export function MemoryHubPage({
  initialTab = 'vault',
  buckets,
  loading,
}: {
  initialTab?: MemoryHubTab
  buckets: BucketMeta[]
  loading: boolean
}) {
  const { t } = useT()
  const queryClient = useQueryClient()
  const [tab, setTab] = useState<MemoryHubTab>(initialTab)
  const [sidebar, setSidebar] = useState<SidebarView>(null)

  useEffect(() => {
    setTab(initialTab)
  }, [initialTab])

  const showDetail = useCallback((
    item: Partial<BucketMeta> & { id: string },
    opts?: { fromNetwork?: boolean },
  ) => {
    if (isCardNode(item.id, item.type)) {
      setSidebar({ kind: 'card', cardId: item.id })
      return
    }

    const existing = buckets.find(b => b.id === item.id)
    const stub: BucketMeta = existing ?? {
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
    }
    setSidebar({ kind: 'memory', bucket: stub, fromNetwork: opts?.fromNetwork })

    void queryClient
      .fetchQuery({
        queryKey: queryKeys.memory(item.id),
        queryFn: () => api.getMemory(item.id),
      })
      .then(d => {
        setSidebar(prev => (
          prev?.kind === 'memory' && prev.bucket.id === item.id
            ? { kind: 'memory', bucket: mapMemoryToBucketMeta(memoryDetailToBucketMeta(d)), fromNetwork: opts?.fromNetwork }
            : prev
        ))
      })
      .catch(() => {
        if (!opts?.fromNetwork) {
          toast.error(t('common.loadFailed'))
        }
      })
  }, [buckets, queryClient, t])

  const labelFor = (key: MemoryHubTab) => {
    switch (key) {
      case 'vault': return t('memories.tabVault')
      case 'search': return t('nav.explore')
      case 'network': return t('nav.network')
      case 'review': return t('nav.externalReview')
    }
  }

  return (
    <div className="page memory-hub-page">
      <h2 className="page-title">{t('nav.memories')}</h2>
      <div className="memories-tabs memory-hub-tabs">
        {TAB_KEYS.map(key => (
          <button
            key={key}
            type="button"
            className={`filter-btn${tab === key ? ' active' : ''}`}
            onClick={() => setTab(key)}
          >
            {labelFor(key)}
          </button>
        ))}
      </div>

      <div className={`memory-hub-layout${sidebar ? ' has-sidebar' : ''}`}>
        <div className="memory-hub-main">
          {tab === 'vault' && (
            <MemoriesPage
              buckets={buckets}
              loading={loading}
              onSelect={showDetail}
              forceTab="vault"
              hideTabs
              embedded
            />
          )}
          {tab === 'search' && <SearchPage onSelect={showDetail} />}
          {tab === 'network' && (
            <NetworkPage onSelect={item => showDetail(item, { fromNetwork: true })} />
          )}
          {tab === 'review' && <ReviewPage onSelect={showDetail} />}
        </div>

        {sidebar?.kind === 'memory' && (
          <MemoryDetail
            variant="embedded"
            bucket={sidebar.bucket}
            hideTraceActions={!!sidebar.fromNetwork}
            onClose={() => setSidebar(null)}
            onNavigate={id => {
              const b = buckets.find(x => x.id === id)
              if (b) {
                setSidebar({ kind: 'memory', bucket: b, fromNetwork: sidebar.fromNetwork })
              } else {
                queryClient
                  .fetchQuery({
                    queryKey: queryKeys.memory(id),
                    queryFn: () => api.getMemory(id),
                  })
                  .then(d => setSidebar({
                    kind: 'memory',
                    bucket: mapMemoryToBucketMeta(memoryDetailToBucketMeta(d)),
                    fromNetwork: sidebar.fromNetwork,
                  }))
                  .catch(e => toast.error(e instanceof Error ? e.message : t('common.loadFailed')))
              }
            }}
            onUpdated={() => queryClient.invalidateQueries({ queryKey: queryKeys.buckets })}
          />
        )}

        {sidebar?.kind === 'card' && (
          <MemoryCardDetail
            variant="embedded"
            cardId={sidebar.cardId}
            onClose={() => setSidebar(null)}
          />
        )}

        {sidebar?.kind === 'conflict' && (
          <aside className="memory-detail-sidebar">
            <div className="memory-detail-sidebar-inner conflict-sidebar-inner">
              <ConflictConfirmPanel
                conflicts={sidebar.conflicts}
                sessionId={sidebar.sessionId}
                onClose={() => setSidebar(null)}
                onCardSelect={id => showDetail({ id })}
                onConfirmed={() => setSidebar(null)}
              />
            </div>
          </aside>
        )}
      </div>
    </div>
  )
}
