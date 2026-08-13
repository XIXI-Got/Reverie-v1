/** Relative chat timestamp: today �� HH:mm, yesterday �� label + time, else date. */
export function formatRelativeChatTime(
  iso: string | undefined,
  t: (key: string, params?: Record<string, string | number>) => string,
  formatTime: (date: Date | string | number, options?: Intl.DateTimeFormatOptions) => string,
): { label: string; full: string } {
  if (!iso) return { label: '��', full: '��' }
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return { label: '��', full: '��' }
  const now = new Date()
  const full = formatTime(d, { year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })
  const isToday = d.toDateString() === now.toDateString()
  const yesterday = new Date(now)
  yesterday.setDate(yesterday.getDate() - 1)
  const isYesterday = d.toDateString() === yesterday.toDateString()
  const time = formatTime(d, { hour: '2-digit', minute: '2-digit' })
  if (isToday) return { label: time, full }
  if (isYesterday) return { label: `${t('chat.yesterday')} ${time}`, full }
  return {
    label: `${d.getMonth() + 1}/${d.getDate()} ${time}`,
    full,
  }
}
