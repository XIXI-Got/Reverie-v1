import { useState, useEffect, useCallback } from 'react'
import { toast } from 'sonner'
import { api, type BucketMeta, type BreathHit } from '../lib/api'
import { useT } from '../contexts/LanguageContext'

function mapBreathHitsToResults(hits: BreathHit[]): BreathHit[] {
  const maxScore = Math.max(...hits.map(h => h.retrieval_score ?? h.score ?? 0), 0.001)
  return hits.map(h => ({
    ...h,
    normalized: (h.retrieval_score ?? h.score ?? 0) / maxScore,
  }))
}

export function SearchPage({ onSelect }: { onSelect: (item: Partial<BucketMeta> & { id: string }) => void }) {
  const { t } = useT()
  const [query,   setQuery]   = useState('')
  const [results, setResults] = useState<BreathHit[]>([])
  const [loading, setLoading] = useState(false)
  const [searched, setSearched] = useState(false)
  const [surfacingMode, setSurfacingMode] = useState(false)
  const [matchMode, setMatchMode] = useState<'fuzzy' | 'exact'>('fuzzy')

  function networkTypeLabel(type: string): string {
    switch (type) {
      case 'dynamic':   return t('search.typeDynamic')
      case 'permanent': return t('search.typePermanent')
      case 'feel':      return 'feel'
      case 'chain':     return t('search.typeChain')
      case 'archived':  return t('search.typeArchived')
      default:          return type
    }
  }

  useEffect(() => {
    api.memoryMatchSettings()
      .then(s => { if (s?.default_mode) setMatchMode(s.default_mode) })
      .catch(e => toast.error(e instanceof Error ? e.message : t('common.loadFailed')))
  }, [t])

  const loadSurfacing = useCallback(async () => {
    setLoading(true)
    setSearched(true)
    setSurfacingMode(true)
    try {
      const data = await api.breath({ query: '', top_k: 30 })
      const hits: BreathHit[] = (data?.hits ?? data?.results ?? []).map((h: BreathHit) => ({
        id: h.id,
        name: h.name || h.title,
        title: h.title,
        content_preview: h.content_preview || h.summary,
        summary: h.summary,
        timestamp: h.timestamp,
        chain_id: h.chain_id,
        node_index: h.node_index,
        score: h.score,
        retrieval_score: h.retrieval_score ?? h.score,
        type: h.type,
        valence: h.valence,
        arousal: h.arousal,
        last_active: h.last_active,
      }))
      setResults(mapBreathHitsToResults(hits))
    } catch {
      setResults([])
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    loadSurfacing()
  }, [loadSurfacing])

  async function handleSearch() {
    const q = query.trim()
    if (!q) {
      await loadSurfacing()
      return
    }
    setLoading(true)
    setSearched(true)
    setSurfacingMode(false)
    try {
      const data = await api.queryMemories(q, { limit: 30, match_mode: matchMode })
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
      setResults(mapBreathHitsToResults(hits))
    } catch {
      setResults([])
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
    <div className="page search-page">
      <div className="search-header">
        <div className="search-subtitle">{t('search.subtitle')}</div>
        <div className="search-bar">
          <input
            className="search-input"
            placeholder={t('search.placeholder')}
            value={query}
            onChange={e => setQuery(e.target.value)}
            onKeyDown={e => { if (e.key === 'Enter') handleSearch() }}
          />
          <button className="search-btn" onClick={handleSearch} disabled={loading}>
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
          <span className="config-hint" style={{ alignSelf: 'center' }} dangerouslySetInnerHTML={{ __html: t('search.hint') }} />
        </div>
        {surfacingMode && !loading && (
          <div className="search-surfacing-hint">{t('search.surfacingMode')}</div>
        )}
      </div>

      {loading && (
        <div className="loading-text">
          {surfacingMode && !query.trim() ? t('search.loadingSurfacing') : t('search.searching')}
        </div>
      )}

      {!loading && searched && results.length === 0 && (
        <div className="loading-text">
          {surfacingMode ? t('search.noSurfacing') : t('search.noResults')}
        </div>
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
                    {surfacingMode
                      ? (r.type ? networkTypeLabel(r.type) : t('search.surfaced'))
                      : (r.chain_id ? t('common.chainLabel', { id: r.chain_id }) : (r.source || ''))}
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
