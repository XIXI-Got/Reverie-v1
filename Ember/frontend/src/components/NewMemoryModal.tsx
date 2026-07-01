import { useState } from 'react'
import { X, Plus, Send, Loader2 } from 'lucide-react'
import { toast } from 'sonner'
import { useT } from '../contexts/LanguageContext'
import { api, type CreateMemoryPayload } from '../lib/api'

interface NewMemoryModalProps {
  isOpen: boolean
  onClose: () => void
  onSuccess: () => void
}

export function NewMemoryModal({ isOpen, onClose, onSuccess }: NewMemoryModalProps) {
  const { t } = useT()
  const [content, setContent] = useState('')
  const [name, setName] = useState('')
  const [domainInput, setDomainInput] = useState('')
  const [domains, setDomains] = useState<string[]>([])
  const [interest, setInterest] = useState(0.6)
  const [importance, setImportance] = useState(5)
  const [sourceUrl, setSourceUrl] = useState('')
  const [pinned, setPinned] = useState(false)
  const [submitting, setSubmitting] = useState(false)

  if (!isOpen) return null

  const addDomain = () => {
    const d = domainInput.trim()
    if (d && !domains.includes(d)) {
      setDomains([...domains, d])
    }
    setDomainInput('')
  }

  const removeDomain = (d: string) => {
    setDomains(domains.filter(x => x !== d))
  }

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && domainInput.trim()) {
      e.preventDefault()
      addDomain()
    }
  }

  const resetForm = () => {
    setContent('')
    setName('')
    setDomains([])
    setDomainInput('')
    setInterest(0.6)
    setImportance(5)
    setSourceUrl('')
    setPinned(false)
  }

  const handleClose = () => {
    resetForm()
    onClose()
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()

    if (!content.trim()) {
      toast.error(t('newMemory.contentRequired'))
      return
    }

    setSubmitting(true)

    const payload: CreateMemoryPayload = {
      content: content.trim(),
      name: name.trim() || undefined,
      domain: domains.length > 0 ? domains : undefined,
      importance: Math.round(importance),
      custom_scores: {
        interest: Number(interest.toFixed(2)),
      },
      source: sourceUrl.trim() || undefined,
      pinned,
    }

    try {
      const res = await api.createMemory(payload)
      toast.success(t('newMemory.created', {
        id: res.bucket_id?.slice(0, 8) || t('newMemory.successFallback'),
      }))
      onSuccess()
      handleClose()
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : String(err)
      toast.error(t('newMemory.createFailed', { msg }))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="fixed inset-0 z-[100] flex items-center justify-center bg-black/60 backdrop-blur-sm p-4">
      <div
        className="glass-card w-full max-w-2xl max-h-[92vh] overflow-auto"
        onClick={e => e.stopPropagation()}
      >
        <div className="flex items-center justify-between px-6 pt-5 pb-4 border-b border-[var(--glass-border)]">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-xl bg-gradient-to-br from-amber-500 to-purple-400 flex items-center justify-center">
              <Plus className="w-4.5 h-4.5 text-[#0f1117]" />
            </div>
            <div>
              <div className="font-semibold text-lg tracking-tight">{t('newMemory.title')}</div>
              <div className="text-xs text-reverie-text-muted -mt-0.5">{t('newMemory.subtitle')}</div>
            </div>
          </div>
          <button
            onClick={handleClose}
            className="w-9 h-9 rounded-full hover:bg-white/5 flex items-center justify-center text-reverie-text-muted hover:text-reverie-text-primary transition"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="p-6 space-y-5">
          <div>
            <label className="block text-xs font-medium text-reverie-text-secondary mb-1.5">
              {t('newMemory.contentLabel')} <span className="text-amber-400">*</span>
            </label>
            <textarea
              value={content}
              onChange={e => setContent(e.target.value)}
              placeholder={t('newMemory.contentPlaceholder')}
              className="input-glass min-h-[120px] resize-y"
              required
            />
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-medium text-reverie-text-secondary mb-1.5">{t('newMemory.nameOptional')}</label>
              <input
                type="text"
                value={name}
                onChange={e => setName(e.target.value)}
                placeholder={t('newMemory.namePlaceholder')}
                className="input-glass"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-reverie-text-secondary mb-1.5">{t('newMemory.sourceUrlOptional')}</label>
              <input
                type="url"
                value={sourceUrl}
                onChange={e => setSourceUrl(e.target.value)}
                placeholder="https://..."
                className="input-glass"
              />
            </div>
          </div>

          <div>
            <label className="block text-xs font-medium text-reverie-text-secondary mb-1.5">{t('newMemory.domainTags')}</label>
            <div className="flex gap-2">
              <input
                type="text"
                value={domainInput}
                onChange={e => setDomainInput(e.target.value)}
                onKeyDown={handleKeyDown}
                placeholder={t('newMemory.domainPlaceholder')}
                className="input-glass flex-1"
              />
              <button
                type="button"
                onClick={addDomain}
                className="btn-purple !px-4"
                disabled={!domainInput.trim()}
              >
                {t('common.add')}
              </button>
            </div>
            {domains.length > 0 && (
              <div className="flex flex-wrap gap-1.5 mt-2">
                {domains.map(d => (
                  <span
                    key={d}
                    className="inline-flex items-center gap-1 px-3 py-0.5 text-xs rounded-full bg-purple-500/10 border border-purple-400/30 text-purple-300"
                  >
                    {d}
                    <button type="button" onClick={() => removeDomain(d)} className="hover:text-red-400">
                      <X className="w-3 h-3" />
                    </button>
                  </span>
                ))}
              </div>
            )}
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-6 pt-2">
            <div>
              <div className="flex items-baseline justify-between mb-1.5">
                <label className="text-xs font-medium text-reverie-text-secondary">{t('newMemory.interestLabel')}</label>
                <span className="font-mono text-sm tabular-nums text-amber-400">{interest.toFixed(2)}</span>
              </div>
              <input
                type="range"
                min={0}
                max={1}
                step={0.01}
                value={interest}
                onChange={e => setInterest(parseFloat(e.target.value))}
                className="w-full accent-amber-500"
              />
              <div className="flex justify-between text-[10px] text-reverie-text-muted mt-0.5">
                <div>{t('newMemory.low')}</div><div>{t('newMemory.high')}</div>
              </div>
            </div>

            <div>
              <div className="flex items-baseline justify-between mb-1.5">
                <label className="text-xs font-medium text-reverie-text-secondary">{t('newMemory.importanceLabel')}</label>
                <span className="font-mono text-sm tabular-nums text-purple-400">{importance}</span>
              </div>
              <input
                type="range"
                min={1}
                max={10}
                step={1}
                value={importance}
                onChange={e => setImportance(parseInt(e.target.value))}
                className="w-full accent-purple-500"
              />
              <div className="flex justify-between text-[10px] text-reverie-text-muted mt-0.5">
                <div>{t('newMemory.importanceLow')}</div><div>{t('newMemory.importanceHigh')}</div>
              </div>
            </div>
          </div>

          <label className="flex items-center gap-2 text-sm text-reverie-text-secondary cursor-pointer select-none">
            <input
              type="checkbox"
              checked={pinned}
              onChange={e => setPinned(e.target.checked)}
              className="accent-amber-500 w-4 h-4"
            />
            <span>{t('newMemory.markPinned')}</span>
          </label>

          <div className="pt-4 flex justify-end gap-3 border-t border-[var(--glass-border)]">
            <button
              type="button"
              onClick={handleClose}
              className="btn-purple"
              disabled={submitting}
            >
              {t('common.cancel')}
            </button>
            <button
              type="submit"
              className="btn-amber flex items-center gap-2 disabled:opacity-60"
              disabled={submitting || !content.trim()}
            >
              {submitting ? (
                <><Loader2 className="w-4 h-4 animate-spin" /> {t('newMemory.saving')}</>
              ) : (
                <><Send className="w-4 h-4" /> {t('newMemory.saveToVault')}</>
              )}
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}
