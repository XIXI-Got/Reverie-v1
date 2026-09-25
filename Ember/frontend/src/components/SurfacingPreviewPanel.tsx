import { useState, useCallback } from 'react'
import { api, type EmergeHit } from '../lib/api'
import { useT } from '../contexts/LanguageContext'

export function SurfacingPreviewPanel() {
  const { t } = useT()
  const [loading, setLoading] = useState(false)
  const [hits, setHits] = useState<EmergeHit[]>([])
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const data = await api.emerge({ query: '', top_k: 20 })
      setHits((data?.hits ?? data?.results ?? []) as EmergeHit[])
    } catch (e: unknown) {
      setHits([])
      setError(e instanceof Error ? e.message : t('common.loadFailed'))
    } finally {
      setLoading(false)
    }
  }, [t])

  return (
    <div className="surfacing-preview-panel">
      <p className="config-hint">{t('config.surfacingPreviewHint')}</p>
      <button type="button" className="config-btn" disabled={loading} onClick={() => void load()}>
        {loading ? '��' : t('config.runSurfacingPreview')}
      </button>
      {error && <div className="config-hint" style={{ color: 'var(--danger)' }}>{error}</div>}
      {hits.length > 0 && (
        <ul className="surfacing-preview-list">
          {hits.map(h => (
            <li key={h.id}>
              <strong>{h.name || h.title || h.id}</strong>
              {typeof h.retrieval_score === 'number' && (
                <span> �� {h.retrieval_score.toFixed(2)}</span>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
