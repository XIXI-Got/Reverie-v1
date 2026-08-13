import { useState, useEffect } from 'react'
import { toast } from 'sonner'
import { api, type BucketMeta, type BreathHit } from '../lib/api'
import { useT } from '../contexts/LanguageContext'

function mapQueryHitsToResults(hits: BreathHit[]): BreathHit[] {
  const maxScore = Math.max(...hits.map(h => h.retrieval_score ?? h.score ?? 0), 0.001)
  return hits.map(h => ({
    ...h,
    normalized: (h.retrieval_score ?? h.score ?? 0) / maxScore,
  }))
}

export function SearchPage({ onSelect }: { onSelect: (item: Partial<BucketMeta> & { id: string }) => void }) {
  const { t } = useT()
  const [query, setQuery] = useState('')
  const [results, setResults] = useState<BreathHit[]>([])
  const [loading, setLoading] = useState(false)
  const [searched, setSearched] = useState(false)
  const [matchMode, setMatchMode] = useState<'fuzzy' | 'exact'>('fuzzy')

  useEffect(() => {
    api.memoryMatchSettings()
      .then(s => { if (s?.default_mode) setMatchMode(s.default_mode) })
      .catch(e => toast.error(e instanceof Error ? e.message : t('common.loadFailed')))
  }, [t])

  async function handleSearch() {
    const q = query.trim()
    if (!q) return
    setLoading(true)
    setSearched(true)
    try {
      const data = await api.queryMemories(q, {
        limit: 30,
        match_mode: matchMode,
        semantic: false,
        timeoutMs: 90000,
      })
      const hits: BreathHit[] = (data?.hits ?? []).map(h => ({
        id: h.id,
        name: h.title || h.name,
        title: h.title,
        content_preview: h.summary || h.content_preview,
        summary: h.summary,
        timestamp: h.timestamp,
        chain_id: h.chain_id,
        node_index: h.node_index,
        score: h.score,
        retrieval_score: h.score,
        match_mode: h.match_mode,
        source: h.source,
      }))
      setResults(mapQueryHitsToResults(hits))
    } catch (e: unknown) {
      setResults([])
      const msg = e instanceof Error ? e.message : t('common.loadFailed')
      toast.error(msg === 'search timeout' ? t('search.timeout') : msg)
    } finally {
      setLoading(false)
    }
  }

  async function saveMatchMode(mode: 'fuzzy' | 'exact') {
    setMatchMode(mode)
    try {
      await api.updateMemoryMatchSettings({ default_mode: mode })
    } catch { /* keep local mode */ }
  }

  return (
    <div className="search-page search-page--explore">
      <div className="search-header">
        <div className="search-subtitle">{t('search.exploreSubtitle')}</div>
        <div className="search-bar">
          <input
            className="search-input"
            placeholder={t('search.placeholder')}
            value={query}
            onChange={e => setQuery(e.target.value)}
            onKeyDown={e => { if (e.key === 'Enter') void handleSearch() }}
          />
          <button className="search-btn" onClick={() => void handleSearch()} disabled={loading || !query.trim()}>
            {loading ? '…' : t('search.query')}
          </button>
        </div>
        <div className="search-mode-row" style={{ display: 'flex', gap: '0.5rem', marginTop: '0.75rem', flexWrap: 'wrap' }}>
          <button
            type="button"
            className={`filter-btn${matchMode === 'fuzzy' ? ' active' : ''}`}
            onClick={() => saveMatchMode('fuzzy')}
          >
            {t('search.fuzzyMatch')}
          </button>
          <button
            type="button"
            className={`filter-btn${matchMode === 'exact' ? ' active' : ''}`}
            onClick={() => saveMatchMode('exact')}
          >
            {t('search.exactMatch')}
          </button>
        </div>
      </div>

      {loading && <div className="loading-text">{t('search.searching')}</div>}

      {!loading && searched && results.length === 0 && (
        <div className="loading-text">{t('search.noResults')}</div>
      )}

      {!loading && !searched && (
        <div className="loading-text config-hint">{t('search.exploreHint')}</div>
      )}

      {!loading && results.length > 0 && (
        <div className="search-results">
          {results.map((r, i) => (
            <div key={r.id} className="search-result" onClick={() => onSelect(r)}>
              <span className="search-rank">{i + 1}</span>
              <div className="search-result-body">
                <div className="search-result-top">
                  <span className="search-result-title">{r.name || r.id}</span>
                  <span className="search-result-va">
                    {r.chain_id ? t('common.chainLabel', { id: r.chain_id }) : (r.source || '')}
                  </span>
                </div>
                {r.timestamp && (
                  <div className="search-result-meta">
                    {r.timestamp}{r.node_index != null ? t('search.nodeIndex', { n: r.node_index }) : ''}
                  </div>
                )}
                {(r.content_preview || r.summary) && (
                  <div className="search-result-preview">{r.content_preview || r.summary}</div>
                )}
              </div>
              <span className="search-score">{(r.normalized ?? 0).toFixed(1)}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
