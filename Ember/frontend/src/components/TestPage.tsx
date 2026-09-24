import { useState, useCallback, useEffect } from 'react'
import { useT } from '../contexts/LanguageContext'
import { api } from '../lib/api'

type LogEntry = { time: string; level: 'info' | 'ok' | 'err'; text: string }

function now(lang: 'zh' | 'en') {
  const locale = lang === 'zh' ? 'zh-CN' : 'en-US'
  return new Date().toLocaleTimeString(locale, { hour12: false })
}

function logPush(set: React.Dispatch<React.SetStateAction<LogEntry[]>>, level: LogEntry['level'], text: string, lang: 'zh' | 'en') {
  set(prev => [...prev.slice(-80), { time: now(lang), level, text }])
}

export function TestPage({ embedded = false }: { embedded?: boolean }) {
  const { t, lang } = useT()
  const [query, setQuery] = useState('')
  const [debugRows, setDebugRows] = useState<any[]>([])
  const [debugMeta, setDebugMeta] = useState('')
  const [debugLoading, setDebugLoading] = useState(false)
  const [logs, setLogs] = useState<LogEntry[]>([])
  const [running, setRunning] = useState<string | null>(null)
  const [demoPresent, setDemoPresent] = useState(false)
  const [demoEnabled, setDemoEnabled] = useState(false)
  const [demoBusy, setDemoBusy] = useState(false)
  const [labActive, setLabActive] = useState(false)
  const [labBusy, setLabBusy] = useState(false)

  useEffect(() => {
    api.demoStatus()
      .then(d => {
        setDemoEnabled(d?.enabled === true)
        setDemoPresent(!!d?.present && d?.enabled === true)
      })
      .catch(() => {
        setDemoEnabled(false)
        setDemoPresent(false)
      })
    api.labStatus()
      .then(d => setLabActive(!!d?.lab_store))
      .catch(() => setLabActive(false))
  }, [])

  const runDebug = useCallback(async () => {
    setDebugLoading(true)
    try {
      const data = await api.breathDebug(query)
      setDebugRows(data.results || [])
      setDebugMeta(t('test.thresholdMeta', {
        passed: data.passed_count ?? 0,
        total: data.total_candidates ?? 0,
        threshold: data.threshold ?? 0,
      }))
      logPush(setLogs, 'ok', t('test.logBreathDebug', { n: data.passed_count ?? 0 }), lang)
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : t('test.logBreathDebugFailed')
      logPush(setLogs, 'err', msg, lang)
      setDebugRows([])
      setDebugMeta('')
    } finally {
      setDebugLoading(false)
    }
  }, [query, t, lang])

  async function runTool(name: string, fn: () => Promise<void>) {
    setRunning(name)
    try {
      await fn()
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : String(e)
      logPush(setLogs, 'err', `${name}: ${msg}`, lang)
    } finally {
      setRunning(null)
    }
  }

  return (
    <div className={embedded ? 'test-page-embedded' : 'page test-page'}>
      {!embedded && (
        <>
          <h2 className="page-title">{t('test.title')}</h2>
          <p className="test-desc">{t('test.description')}</p>
        </>
      )}

      <section className="test-section">
        <div className="config-section-title">{t('test.labTitle')}</div>
        <p className="test-desc" style={{ marginTop: 0 }}>
          {labActive ? t('test.labHintActive') : t('test.labHintLive')}
        </p>
        {labActive && (
          <div className="test-tools">
            <button
              className="test-tool-btn"
              disabled={labBusy || !!running}
              onClick={() => runTool('lab-wipe', async () => {
                setLabBusy(true)
                try {
                  const d = await api.labWipe()
                  logPush(setLogs, 'ok', t('test.labWipeOk', {
                    n: d.deleted_files ?? 0,
                  }), lang)
                } finally {
                  setLabBusy(false)
                }
              })}
            >
              {labBusy ? '…' : t('test.labWipe')}
            </button>
          </div>
        )}
        {labActive && (
          <div className="test-meta">{t('test.labActive')}</div>
        )}
      </section>

      <section className="test-section">
        <div className="config-section-title">{t('test.breathDebug')}</div>
        <div className="search-bar">
          <input className="search-input" placeholder={t('test.searchPlaceholder')}
            value={query} onChange={e => setQuery(e.target.value)}
            onKeyDown={e => { if (e.key === 'Enter') runDebug() }} />
          <button className="search-btn" onClick={runDebug} disabled={debugLoading}>
            {debugLoading ? '…' : t('test.compute')}
          </button>
        </div>
        {debugMeta && <div className="test-meta">{debugMeta}</div>}
        {debugRows.length > 0 && (
          <div className="test-table-wrap">
            <table className="test-table">
              <thead>
                <tr>
                  <th>{t('test.colName')}</th>
                  <th>{t('test.colNormalized')}</th>
                  <th>{t('test.colTopic')}</th>
                  <th>{t('test.colEmotion')}</th>
                  <th>{t('test.colTime')}</th>
                  <th>{t('test.colPassed')}</th>
                </tr>
              </thead>
              <tbody>
                {debugRows.map(r => (
                  <tr key={r.id} className={r.passed_threshold ? 'row-pass' : ''}>
                    <td>{r.name}</td>
                    <td>{r.normalized}</td>
                    <td>{r.scores?.topic}</td>
                    <td>{r.scores?.emotion}</td>
                    <td>{r.scores?.time}</td>
                    <td>{r.passed_threshold ? '✓' : '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {demoEnabled && (
        <details className="test-developer">
          <summary className="test-developer-summary">{t('test.developer')}</summary>
          <section className="test-section">
            <div className="config-section-title">{t('test.demoData')}</div>
            <p className="test-desc" style={{ marginTop: 0 }}>{t('test.demoHint')}</p>
            <div className="test-tools">
              <button
                className="test-tool-btn"
                disabled={demoBusy || !!running}
                onClick={() => runTool('demo-seed', async () => {
                  setDemoBusy(true)
                  try {
                    const d = await api.demoSeed()
                    setDemoPresent(true)
                    if (d.status === 'already_present') {
                      logPush(setLogs, 'ok', t('test.demoRepairOk', {
                        embeddings: d.embeddings_written ?? 0,
                      }), lang)
                    } else {
                      logPush(setLogs, 'ok', t('test.demoSeedOk', {
                        buckets: d.bucket_count ?? 0,
                        embeddings: d.embeddings_written ?? 0,
                      }), lang)
                    }
                  } finally {
                    setDemoBusy(false)
                  }
                })}
              >
                {demoBusy ? '…' : t('test.demoSeed')}
              </button>
              <button
                className="test-tool-btn"
                disabled={demoBusy || !demoPresent || !!running}
                onClick={() => runTool('demo-clear', async () => {
                  setDemoBusy(true)
                  try {
                    const d = await api.demoClear()
                    setDemoPresent(false)
                    logPush(setLogs, 'ok', t('test.demoClearOk', {
                      n: d.deleted_buckets ?? 0,
                    }), lang)
                  } finally {
                    setDemoBusy(false)
                  }
                })}
              >
                {demoBusy ? '…' : t('test.demoClear')}
              </button>
            </div>
            {demoPresent && (
              <div className="test-meta">{t('test.demoActive')}</div>
            )}
          </section>
        </details>
      )}

      <section className="test-section">
        <div className="config-section-title">{t('test.log')}</div>
        <div className="test-log">
          {logs.length === 0 && <div className="test-log-empty">{t('test.noLog')}</div>}
          {logs.map((l, i) => (
            <div key={i} className={`test-log-line log-${l.level}`}>
              <span className="test-log-time">{l.time}</span>
              {l.text}
            </div>
          ))}
        </div>
      </section>
    </div>
  )
}
