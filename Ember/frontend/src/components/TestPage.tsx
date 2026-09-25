import { useState, useEffect } from 'react'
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
  const [logs, setLogs] = useState<LogEntry[]>([])
  const [running, setRunning] = useState<string | null>(null)
  const [labActive, setLabActive] = useState(false)
  const [labBusy, setLabBusy] = useState(false)

  useEffect(() => {
    api.labStatus()
      .then(d => setLabActive(!!d?.lab_store))
      .catch(() => setLabActive(false))
  }, [])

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
