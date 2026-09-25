import { useState, useEffect } from 'react'
import { toast } from 'sonner'
import { api, type MemoryListItem, type EmergeHit } from '../lib/api'
import { useT } from '../contexts/LanguageContext'

function mapSearchHitsToResults(hits: EmergeHit[]): EmergeHit[] {
  const maxScore = Math.max(...hits.map(h => h.retrieval_score ?? h.score ?? 0), 0.001)
  return hits.map(h => ({
    ...h,
    normalized: (h.retrieval_score ?? h.score ?? 0) / maxScore,
  }))
}

export function SearchPage({ onSelect }: { onSelect: (item: Partial<MemoryListItem> & { id: string }) => void }) {
  const { t } = useT()
  const [query, setQuery] = useState('')
  const [results, setResults] = useState<EmergeHit[]>([])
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
      const data = await api.searchCards(q, { timeoutMs: 90000 })
      const hits: EmergeHit[] = (data?.results ?? []).map(h => ({
        id: h.id,
        name: h.title,
        title: h.title,
        content_preview: h.summary,
        summary: h.summary,
        timestamp: h.timestamp,
        category: h.category,
        score: h.score,
        retrieval_score: h.score,
        source: h.source,
      }))
      setResults(mapSearchHitsToResults(hits))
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
                    {r.category || r.source || ''}
                  </span>
                </div>
                {r.timestamp && (
                  <div className="search-result-meta">{r.timestamp}</div>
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
