import { useCallback, useEffect, useMemo, useState } from 'react'
import { api, type ProjectSummary, type VersionLogEntry } from '../lib/api'
import { useT } from '../contexts/LanguageContext'

const PROJECT_KEY = 'ember.versionLog.projectId'

function opLabel(op: string | undefined, t: (k: string) => string): string {
  const o = (op || '').toLowerCase()
  if (o === 'write') return t('versionLog.opWrite')
  if (o === 'mkdir') return t('versionLog.opMkdir')
  if (o === 'restore') return t('versionLog.opRestore')
  return op || '—'
}

function formatTs(iso: string | undefined): string {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
}

export function VersionLogPage() {
  const { t } = useT()
  const [projects, setProjects] = useState<ProjectSummary[]>([])
  const [projectId, setProjectId] = useState(() => {
    try {
      return localStorage.getItem(PROJECT_KEY) || ''
    } catch {
      return ''
    }
  })
  const [pathFilter, setPathFilter] = useState('')
  const [pathDraft, setPathDraft] = useState('')
  const [entries, setEntries] = useState<VersionLogEntry[]>([])
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    let cancelled = false
    void api.listProjects()
      .then(res => {
        if (cancelled) return
        const list = res.projects || []
        setProjects(list)
        setProjectId(prev => {
          if (prev && list.some(p => p.id === prev)) return prev
          return list[0]?.id || ''
        })
      })
      .catch(err => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : t('common.loadFailed'))
        }
      })
    return () => { cancelled = true }
  }, [t])

  useEffect(() => {
    try {
      if (projectId) localStorage.setItem(PROJECT_KEY, projectId)
    } catch { /* ignore */ }
  }, [projectId])

  const load = useCallback(async () => {
    if (!projectId) {
      setEntries([])
      setTotal(0)
      return
    }
    setLoading(true)
    setError('')
    try {
      const res = await api.getProjectChangelog(projectId, {
        path: pathFilter.trim() || undefined,
        limit: 500,
      })
      setEntries(res.entries || [])
      setTotal(Number(res.total || 0))
    } catch (err) {
      setEntries([])
      setTotal(0)
      setError(err instanceof Error ? err.message : t('common.loadFailed'))
    } finally {
      setLoading(false)
    }
  }, [projectId, pathFilter, t])

  useEffect(() => {
    void load()
  }, [load])

  const pathOptions = useMemo(() => {
    const set = new Set<string>()
    for (const e of entries) {
      const p = (e.path || '').trim()
      if (p) set.add(p)
    }
    return Array.from(set).sort((a, b) => a.localeCompare(b))
  }, [entries])

  return (
    <div className="page version-log-page">
      <h2 className="page-title">{t('versionLog.title')}</h2>
      <p className="config-hint">{t('versionLog.hint')}</p>

      <div className="version-log-toolbar">
        <label className="version-log-field">
          <span>{t('versionLog.project')}</span>
          <select
            className="config-input"
            value={projectId}
            onChange={e => setProjectId(e.target.value)}
            disabled={!projects.length}
          >
            {!projects.length ? (
              <option value="">{t('versionLog.noProjects')}</option>
            ) : (
              projects.map(p => (
                <option key={p.id} value={p.id}>
                  {p.name || p.id}
                </option>
              ))
            )}
          </select>
        </label>

        <label className="version-log-field version-log-field-grow">
          <span>{t('versionLog.pathFilter')}</span>
          <input
            className="config-input"
            list="version-log-paths"
            value={pathDraft}
            placeholder={t('versionLog.pathPlaceholder')}
            onChange={e => setPathDraft(e.target.value)}
            onKeyDown={e => {
              if (e.key === 'Enter') setPathFilter(pathDraft.trim())
            }}
          />
          <datalist id="version-log-paths">
            {pathOptions.map(p => (
              <option key={p} value={p} />
            ))}
          </datalist>
        </label>

        <div className="version-log-actions">
          <button
            type="button"
            className="config-btn"
            onClick={() => setPathFilter(pathDraft.trim())}
            disabled={!projectId || loading}
          >
            {t('versionLog.applyFilter')}
          </button>
          <button
            type="button"
            className="config-btn config-btn-sm"
            onClick={() => {
              setPathDraft('')
              setPathFilter('')
            }}
            disabled={loading}
          >
            {t('versionLog.clearFilter')}
          </button>
          <button
            type="button"
            className="config-btn config-btn-sm"
            onClick={() => void load()}
            disabled={!projectId || loading}
          >
            {t('versionLog.refresh')}
          </button>
        </div>
      </div>

      {error ? <p className="version-log-error">{error}</p> : null}

      <div className="version-log-meta">
        {loading
          ? t('common.loading')
          : t('versionLog.count', { shown: entries.length, total })}
        {pathFilter ? ` · ${pathFilter}` : ''}
      </div>

      {!loading && !entries.length ? (
        <div className="version-log-empty">
          {projectId ? t('versionLog.empty') : t('versionLog.noProjects')}
        </div>
      ) : (
        <ul className="version-log-list">
          {entries.map((e, i) => {
            const key = `${e.ts || ''}-${e.op || ''}-${e.path || ''}-${e.snapshot || ''}-${i}`
            return (
              <li key={key} className="version-log-item">
                <div className="version-log-item-head">
                  <span className={`version-log-op op-${(e.op || '').toLowerCase()}`}>
                    {opLabel(e.op, t)}
                  </span>
                  <time className="version-log-ts" dateTime={e.ts || e.created_at}>
                    {formatTs(e.ts || e.created_at)}
                  </time>
                </div>
                <div className="version-log-path">{e.path || '—'}</div>
                {e.summary?.trim() ? (
                  <div className="version-log-summary">{e.summary}</div>
                ) : null}
                <div className="version-log-item-meta">
                  {e.snapshot ? (
                    <span>{t('versionLog.snapshot')}: {e.snapshot}</span>
                  ) : null}
                  {e.pre_snapshot ? (
                    <span>{t('versionLog.preSnapshot')}: {e.pre_snapshot}</span>
                  ) : null}
                  {e.file_created_at ? (
                    <span>{t('versionLog.fileCreated')}: {formatTs(e.file_created_at)}</span>
                  ) : null}
                  {e.file_modified_at ? (
                    <span>{t('versionLog.fileModified')}: {formatTs(e.file_modified_at)}</span>
                  ) : null}
                  {typeof e.bytes === 'number' ? (
                    <span>{e.bytes} bytes</span>
                  ) : null}
                </div>
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}
