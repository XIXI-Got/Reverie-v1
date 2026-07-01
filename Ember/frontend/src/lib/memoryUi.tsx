import { useT } from '../contexts/LanguageContext'
import { SCORE_DIMENSIONS } from './api'

export function timeAgo(iso: string | null, justNowLabel = 'Just now'): string {
  if (!iso) return '—'
  const h = Math.floor((Date.now() - new Date(iso).getTime()) / 3_600_000)
  if (h < 1) return justNowLabel
  if (h < 24) return `${h}h ago`
  const d = Math.floor(h / 24)
  if (d < 30) return `${d}d ago`
  if (d < 365) return `${Math.floor(d / 30)}mo ago`
  return `${Math.floor(d / 365)}y ago`
}

export function formatDate(iso: string | null): string {
  if (!iso) return '—'
  const d = new Date(iso)
  return `${d.getFullYear()}.${String(d.getMonth()+1).padStart(2,'0')}.${String(d.getDate()).padStart(2,'0')}`
}

export function vaDotClass(valence: number): string {
  if (valence > 0.65) return 'va-dot dot-high'
  if (valence < 0.35) return 'va-dot dot-low'
  return 'va-dot dot-mid'
}

const SCORE_LABEL_KEYS: Record<string, string> = {
  interest: 'scores.interest',
  inspiration: 'scores.inspiration',
  openness: 'scores.openness',
  certainty: 'scores.certainty',
  novelty: 'scores.novelty',
}

export function ScoreBars({ scores }: { scores: Record<string, unknown> }) {
  const { t } = useT()
  const entries = SCORE_DIMENSIONS
    .filter(k => typeof scores[k] === 'number')
    .map(k => [k, scores[k] as number] as const)
  if (entries.length === 0) return null
  return (
    <div className="score-bars">
      <div className="score-bars-title">{t('memories.dimensionScores')}</div>
      {entries.map(([k, v]) => (
        <div key={k} className="score-bar-row">
          <span className="score-bar-lbl">{t(SCORE_LABEL_KEYS[k] ?? k)}</span>
          <div className="score-bar-track">
            <div className="score-bar-fill" style={{ width: `${Math.min(100, (v as number) * 100)}%` }} />
          </div>
          <span className="score-bar-val">{(v as number).toFixed(1)}</span>
        </div>
      ))}
    </div>
  )
}

export function importanceDots(n: number): React.ReactNode {
  const filled = Math.round(n * 5)
  return (
    <span>
      <span style={{ color: 'var(--accent)', letterSpacing: '2px' }}>{'●'.repeat(filled)}</span>
      <span style={{ color: 'var(--border-str)', letterSpacing: '2px' }}>{'○'.repeat(5 - filled)}</span>
    </span>
  )
}
