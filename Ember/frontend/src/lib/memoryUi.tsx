import { useT } from '../contexts/LanguageContext'
import { SCORE_DIMENSIONS, SCORE_LABEL_KEYS } from './api'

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

/** Prefer conversation time, then created, then updated. */
export function cardTimeIso(card: {
  source_at?: string | null
  created?: string | null
  updated?: string | null
} | null | undefined): string | null {
  if (!card) return null
  return card.source_at || card.created || card.updated || null
}

/** Normalize importance to 0–1 for display as `I: 0.x`. */
export function cardImportance01(raw: number | null | undefined): number {
  let v = typeof raw === 'number' && Number.isFinite(raw) ? raw : 0.5
  if (v > 1) v = v / 10
  return Math.max(0, Math.min(1, v))
}

export function formatImportance01(raw: number | null | undefined): string {
  return cardImportance01(raw).toFixed(1)
}

/** Category names that should not also appear as topic tags. */
const CATEGORY_TAG_ALIASES = new Set([
  '个人记忆', '工作记忆', '技术记忆', '未分类',
  '技术知识', '观点讨论',
])

export function isCategoryTag(label: string | null | undefined): boolean {
  return CATEGORY_TAG_ALIASES.has(String(label || '').trim())
}

/** Filter topic labels that duplicate the category tab. */
export function displayTopicLabels(
  labels: string[] | null | undefined,
  category?: string | null,
): string[] {
  const cat = String(category || '').trim()
  const out: string[] = []
  const seen = new Set<string>()
  for (const raw of labels || []) {
    const s = String(raw || '').trim()
    if (!s || isCategoryTag(s) || s === cat || seen.has(s)) continue
    seen.add(s)
    out.push(s)
  }
  return out
}

/**
 * Normalize stored excerpts for reading: speaker turns get clear breaks;
 * collapse runaway blank lines without wiping intentional paragraphs.
 */
export function formatCardExcerpt(text: string | null | undefined): string {
  if (!text) return ''
  let s = String(text).replace(/\r\n/g, '\n').replace(/\r/g, '\n')
  // Turn markers may be glued mid-line on older/live cards.
  s = s.replace(/[ \t]*\[(用户|助手|系统|User|Assistant|System)\][ \t]*/gi, '\n\n[$1]\n')
  s = s.replace(/\n{3,}/g, '\n\n').trim()
  return s
}

export function looksLikeDialogueBody(text: string | null | undefined): boolean {
  return /\[(用户|助手|系统|User|Assistant|System)\]/i.test(String(text || ''))
}

/** Prefer excerpt; live cards often stash dialogue in summary with empty excerpt. */
export function resolveCardBodyText(card: {
  excerpt?: string | null
  summary?: string | null
} | null | undefined): string {
  if (!card) return ''
  const excerpt = String(card.excerpt || '').trim()
  if (excerpt) return formatCardExcerpt(excerpt)
  const summary = String(card.summary || '').trim()
  if (summary && looksLikeDialogueBody(summary)) return formatCardExcerpt(summary)
  return ''
}

export function vaDotClass(valence: number): string {
  if (valence > 0.65) return 'va-dot dot-high'
  if (valence < 0.35) return 'va-dot dot-low'
  return 'va-dot dot-mid'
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
          <span className="score-bar-lbl">
            {SCORE_LABEL_KEYS[k] ? t(`scores.${SCORE_LABEL_KEYS[k]}`) : k}
          </span>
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
