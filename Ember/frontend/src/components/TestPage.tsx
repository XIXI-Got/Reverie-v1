import { useState, useCallback, useEffect } from 'react'
import { toast } from 'sonner'
import { useT } from '../contexts/LanguageContext'
import { api, type TracePayload } from '../lib/api'
import { scenarios, type Scenario, type TestStep } from '../lib/testScenarios'

type LogEntry = { time: string; level: 'info' | 'ok' | 'err'; text: string }

function now(lang: 'zh' | 'en') {
  const locale = lang === 'zh' ? 'zh-CN' : 'en-US'
  return new Date().toLocaleTimeString(locale, { hour12: false })
}

function logPush(set: React.Dispatch<React.SetStateAction<LogEntry[]>>, level: LogEntry['level'], text: string, lang: 'zh' | 'en') {
  set(prev => [...prev.slice(-80), { time: now(lang), level, text }])
}

export function TestPage() {
  const { t, lang } = useT()
  const [query, setQuery] = useState('')
  const [debugRows, setDebugRows] = useState<any[]>([])
  const [debugMeta, setDebugMeta] = useState('')
  const [debugLoading, setDebugLoading] = useState(false)
  const [logs, setLogs] = useState<LogEntry[]>([])
  const [running, setRunning] = useState<string | null>(null)
  const [activeScenario, setActiveScenario] = useState<string | null>(null)
  const [demoPresent, setDemoPresent] = useState(false)
  const [demoBusy, setDemoBusy] = useState(false)

  useEffect(() => {
    api.demoStatus()
      .then(d => setDemoPresent(!!d.present))
      .catch(e => {
        setDemoPresent(false)
        toast.error(e instanceof Error ? e.message : t('common.loadFailed'))
      })
  }, [t])

  const runStep = useCallback(async (step: TestStep): Promise<{ ok: boolean; detail: string }> => {
    switch (step.action) {
      case 'breath': {
        const data = await api.breath({
          query: step.query || undefined,
          domain: step.domain,
          top_k: step.top_k ?? 10,
          use_context: step.use_context ?? true,
        })
        const hits = data?.hits ?? []
        const expect = step.expect_hit ?? step.expect_content ?? []
        if (expect.length === 0) {
          return { ok: true, detail: t('test.stepBreathHits', { n: hits.length }) }
        }
        const texts = hits.map((h: any) => `${h.name || ''} ${h.content_preview || ''} ${h.content || ''}`)
        const missing = expect.filter(e => !texts.some((text: string) => text.includes(e)))
        return missing.length === 0
          ? { ok: true, detail: t('test.stepHit', { items: expect.join(', ') }) }
          : { ok: false, detail: t('test.stepMiss', { items: missing.join(', ') }) }
      }
      case 'wander': {
        const data = await api.wander({ top_k: step.top_k ?? 5, force_noise: step.force_noise })
        const n = (data?.hits ?? []).length
        return { ok: true, detail: `${t('test.stepWander', { n })}${step.expect ? ` (${step.expect})` : ''}` }
      }
      case 'sleep': {
        const data = await api.sleep({ dry_run: step.dry_run ?? true })
        const preview = (data?.result || '').slice(0, 120)
        return { ok: true, detail: preview || t('test.stepSleepDone') }
      }
      case 'ingest': {
        const data = await api.ingest({
          content: step.content ?? '',
          domain: step.domain ?? 'news',
          source_url: step.source_url,
        })
        return data?.status === 'ok'
          ? { ok: true, detail: `ingest → ${data.bucket_id}` }
          : { ok: false, detail: data?.error || t('test.stepIngestFailed') }
      }
      case 'recall': {
        const data = await api.recall(step.top_k)
        return { ok: true, detail: t('test.stepRecall', { n: data?.count ?? 0 }) }
      }
      case 'trace': {
        await api.trace(step as unknown as TracePayload)
        return { ok: true, detail: t('test.stepTraceDone') }
      }
      default:
        return { ok: false, detail: t('test.stepUnknownAction', { action: step.action }) }
    }
  }, [t])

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

  async function runScenario(scenario: Scenario) {
    setActiveScenario(scenario.id)
    logPush(setLogs, 'info', t('test.logScenarioStart', { id: scenario.id, name: scenario.name }), lang)
    try {
      for (const seed of scenario.seed_memories) {
        logPush(setLogs, 'info', t('test.logSeed', {
          name: seed.name || seed.content.slice(0, 20),
        }), lang)
        await api.createMemory({
          content: seed.content,
          name: seed.name,
          domain: seed.domain,
          importance: seed.importance ?? 5,
          custom_scores: seed.custom_scores,
          tags: seed.tags,
          valence: seed.valence,
          arousal: seed.arousal,
        })
      }
      for (const step of scenario.test_steps) {
        logPush(setLogs, 'info', t('test.logStep', {
          action: step.action,
          query: step.query ? ` "${step.query}"` : '',
        }), lang)
        const { ok, detail } = await runStep(step)
        logPush(setLogs, ok ? 'ok' : 'err', `    ${detail}`, lang)
      }
      logPush(setLogs, 'ok', t('test.logScenarioDone', { id: scenario.id }), lang)
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : String(e)
      logPush(setLogs, 'err', t('test.logScenarioFailed', { msg }), lang)
    } finally {
      setActiveScenario(null)
    }
  }

  return (
    <div className="page test-page">
      <h2 className="page-title">{t('test.title')}</h2>
      <p className="test-desc">{t('test.description')}</p>

      <section className="test-section">
        <div className="config-section-title">{t('test.demoData')}</div>
        <p className="test-desc" style={{ marginTop: 0 }}>{t('test.demoHint')}</p>
        <div className="test-tools">
          <button
            className="test-tool-btn"
            disabled={demoBusy}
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
            disabled={demoBusy || !demoPresent}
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

      <section className="test-section">
        <div className="config-section-title">{t('test.manualTools')}</div>
        <div className="test-tools">
          <button className="test-tool-btn" disabled={!!running}
            onClick={() => runTool('tick', async () => {
              const d = await api.tick(1)
              logPush(setLogs, 'ok', t('test.logTick', { tick: d.tick ?? 0 }), lang)
            })}>+1 Tick</button>
          <button className="test-tool-btn" disabled={!!running}
            onClick={() => runTool('recall', async () => {
              const d = await api.recall(5)
              logPush(setLogs, 'ok', t('test.logRecall', { count: d.count }), lang)
            })}>Recall</button>
          <button className="test-tool-btn" disabled={!!running}
            onClick={() => runTool('wander', async () => {
              const d = await api.wander({ top_k: 5 })
              logPush(setLogs, 'ok', t('test.logWander', { count: (d.hits || []).length }), lang)
            })}>Wander</button>
          <button className="test-tool-btn" disabled={!!running}
            onClick={() => runTool('sleep', async () => {
              const d = await api.sleep({ dry_run: true })
              logPush(setLogs, 'ok', (d.result || 'sleep dry_run').slice(0, 80), lang)
            })}>Sleep (dry)</button>
          <button className="test-tool-btn" disabled={!!running}
            onClick={() => runTool('session', async () => {
              const d = await api.getSession()
              logPush(setLogs, 'ok', `session mode=${d.mode} tick=${d.tick}`, lang)
            })}>Session</button>
        </div>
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

      <section className="test-section">
        <div className="config-section-title">{t('test.scenarios')}</div>
        <div className="test-scenarios">
          {scenarios.map(s => (
            <div key={s.id} className="test-scenario-card">
              <div className="test-scenario-name">{s.id}. {s.name}</div>
              <div className="test-scenario-desc">{s.description}</div>
              <div className="test-scenario-meta">
                {t('test.seedCount', { seeds: s.seed_memories.length, steps: s.test_steps.length })}
              </div>
              <button
                className="test-tool-btn"
                disabled={!!running || activeScenario === s.id}
                onClick={() => runScenario(s)}
              >
                {activeScenario === s.id ? t('test.running') : t('test.run')}
              </button>
            </div>
          ))}
        </div>
      </section>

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
