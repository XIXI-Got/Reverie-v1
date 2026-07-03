import type { RefObject } from 'react'
import type { ConversationSummary } from '../../lib/api'
import { useT } from '../../contexts/LanguageContext'
import { IconTrash } from './chatIcons'

export type ConversationListProps = {
  conversations: ConversationSummary[]
  loadingList: boolean
  activeId: string | null
  drawerSearch: string
  renameId: string | null
  renameValue: string
  confirmDeleteId: string | null
  groupLabel: (id: string | null | undefined) => string
  formatConvTime: (iso?: string) => string
  drawerSearchRef?: RefObject<HTMLInputElement | null>
  onDrawerSearchChange: (value: string) => void
  onDrawerSearchSubmit: () => void
  onSelectConversation: (id: string) => void
  onStartRename: (c: ConversationSummary, e: React.MouseEvent) => void
  onRenameValueChange: (value: string) => void
  onCommitRename: (id: string) => void
  onCancelRename: () => void
  onConfirmDelete: (id: string) => void
  onCancelDelete: () => void
  onRequestDelete: (id: string) => void
}

export function ConversationList({
  conversations,
  loadingList,
  activeId,
  drawerSearch,
  renameId,
  renameValue,
  confirmDeleteId,
  groupLabel,
  formatConvTime,
  drawerSearchRef,
  onDrawerSearchChange,
  onDrawerSearchSubmit,
  onSelectConversation,
  onStartRename,
  onRenameValueChange,
  onCommitRename,
  onCancelRename,
  onConfirmDelete,
  onCancelDelete,
  onRequestDelete,
}: ConversationListProps) {
  const { t } = useT()

  return (
    <>
      <input
        ref={drawerSearchRef}
        className="chat-drawer-search"
        placeholder={t('chat.searchConversations')}
        value={drawerSearch}
        onChange={e => onDrawerSearchChange(e.target.value)}
        onKeyDown={e => { if (e.key === 'Enter') onDrawerSearchSubmit() }}
      />
      <div className="chat-drawer-list">
        {loadingList && <div className="chat-drawer-empty">{t('common.loading')}</div>}
        {!loadingList && conversations.length === 0 && (
          <div className="chat-drawer-empty">{t('chat.noConversations')}</div>
        )}
        {conversations.map(c => (
          <div
            key={c.id}
            className={`chat-drawer-item${activeId === c.id ? ' active' : ''}`}
            onClick={() => renameId !== c.id && onSelectConversation(c.id)}
            onContextMenu={e => onStartRename(c, e)}
          >
            <div className="chat-drawer-item-body">
              {renameId === c.id ? (
                <input
                  className="chat-drawer-rename"
                  value={renameValue}
                  autoFocus
                  onClick={e => e.stopPropagation()}
                  onChange={e => onRenameValueChange(e.target.value)}
                  onKeyDown={e => {
                    if (e.key === 'Enter') onCommitRename(c.id)
                    if (e.key === 'Escape') onCancelRename()
                  }}
                  onBlur={() => onCommitRename(c.id)}
                />
              ) : (
                <>
                  <div className="chat-drawer-item-title">{c.title}</div>
                  {c.memory_group_id && (
                    <div className="chat-drawer-item-seed">
                      {t('chat.memoryGroup', { label: groupLabel(c.memory_group_id) })}
                    </div>
                  )}
                  {c.seeded_segment_count || c.seeded_card_count ? (
                    <div className="chat-drawer-item-seed">
                      {c.seeded_segment_count
                        ? t('chat.fromSegments', { n: c.seeded_segment_count })
                        : t('chat.fromCards', { n: c.seeded_card_count ?? 0 })}
                      {c.seed_phase_active ? t('chat.seeding') : t('chat.seeded')}
                    </div>
                  ) : null}
                  <div className="chat-drawer-item-time">{formatConvTime(c.updated_at)}</div>
                </>
              )}
            </div>
            {confirmDeleteId === c.id ? (
              <div className="chat-drawer-confirm" onClick={e => e.stopPropagation()}>
                <span>{t('chat.confirmDelete')}</span>
                <button type="button" onClick={() => onConfirmDelete(c.id)}>{t('common.yes')}</button>
                <button type="button" onClick={onCancelDelete}>{t('common.no')}</button>
              </div>
            ) : (
              <button
                type="button"
                className="chat-drawer-delete"
                title={t('common.delete')}
                onClick={e => { e.stopPropagation(); onRequestDelete(c.id) }}
              >
                <IconTrash />
              </button>
            )}
          </div>
        ))}
      </div>
    </>
  )
}
