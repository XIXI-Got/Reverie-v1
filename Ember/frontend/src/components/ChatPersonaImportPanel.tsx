import { useMemo, useState } from 'react'
import { useT } from '../contexts/LanguageContext'
import { api } from '../lib/api'

type Props = {
  onClose: () => void
  onReady: (groupId: string, label: string) => void
}

/** Persona-only: blank chat + reference text → style profile, no memory cards. */
export function ChatPersonaImportPanel({ onClose, onReady }: Props) {
  const { t } = useT()
  const [label, setLabel] = useState('')
  const [text, setText] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  const canSubmit = useMemo(() => text.trim().length > 0, [text])

  async function handleConfirm() {
    if (!canSubmit || saving) return
    setSaving(true)
    setError('')
    try {
      const ref = text.trim()
      const name = (label.trim() || t('chat.personaGroupDefault')).trim()
      const created = await api.createMemoryGroup({
        label: name,
        source_kind: 'persona_ref',
        source_ref: 'persona-import',
      })
      const group = created.memory_group
      if (!group?.id) throw new Error(t('chat.noGroupReturned'))

      // tone_anchor: keep a compact persona cue; full text is the reference only for tone.
      const tone = ref.length > 800 ? `${ref.slice(0, 797)}…` : ref
      await api.updateGroupStyleProfile(group.id, tone)
      onReady(group.id, group.label || name)
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : t('chat.personaImportFailed'))
    } finally {
      setSaving(false)
    }
  }

  function handleFilePick(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file) return
    const reader = new FileReader()
    reader.onload = () => {
      const body = String(reader.result || '').trim()
      if (body) setText(body)
    }
    reader.readAsText(file, 'utf-8')
  }

  return (
    <div className="chat-memory-import chat-persona-import">
      <div className="chat-drawer-title">{t('chat.personaImportTitle')}</div>
      <p className="seed-card-picker-hint">{t('chat.personaImportHint')}</p>

      <label className="import-field">
        <span>{t('chat.personaName')}</span>
        <input
          className="import-input"
          placeholder={t('chat.personaGroupDefault')}
          value={label}
          onChange={e => setLabel(e.target.value)}
        />
      </label>

      <label className="import-field">
        <span>{t('chat.personaReference')}</span>
        <textarea
          className="import-textarea"
          rows={10}
          placeholder={t('chat.personaReferencePlaceholder')}
          value={text}
          onChange={e => setText(e.target.value)}
        />
      </label>

      <div className="import-field-row">
        <label className="detail-action-btn" style={{ cursor: 'pointer' }}>
          {t('chat.personaPickFile')}
          <input type="file" accept=".txt,.md,.json" hidden onChange={handleFilePick} />
        </label>
      </div>

      {error && <div className="chat-error">{error}</div>}

      <div className="import-actions chat-persona-import-actions">
        <button type="button" className="detail-action-btn" onClick={onClose} disabled={saving}>
          {t('common.cancel')}
        </button>
        <button
          type="button"
          className="config-btn"
          disabled={!canSubmit || saving}
          onClick={() => { void handleConfirm() }}
        >
          {saving ? t('common.loading') : t('chat.personaImportConfirm')}
        </button>
      </div>
    </div>
  )
}
