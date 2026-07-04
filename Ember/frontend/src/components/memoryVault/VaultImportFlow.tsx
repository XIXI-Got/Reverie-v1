import { createPortal } from 'react-dom'
import type { MemoryGroupSummary } from '../../lib/api'
import { ImportMemoryPanel } from '../ImportMemoryPanel'

export function VaultImportFlow({
  open,
  batchGroupId,
  groups,
  onClose,
  onImported,
  onViewGroup,
}: {
  open: boolean
  batchGroupId: string | null
  groups: MemoryGroupSummary[]
  onClose: () => void
  onImported: (groupId: string) => void
  onViewGroup: (groupId: string) => void
}) {
  if (!open) return null

  return createPortal(
    <div className="import-modal-backdrop" onClick={onClose}>
      <div className="import-memory-modal" onClick={ev => ev.stopPropagation()}>
        <ImportMemoryPanel
          batchGroupId={batchGroupId}
          onClose={onClose}
          onImported={res => { if (res) onImported(res.memory_group_id) }}
          onRefresh={() => onImported('')}
          onViewGroup={gid => {
            onClose()
            const g = groups.find(x => x.id === gid)
            if (g) onViewGroup(g.id)
            else onViewGroup(gid)
          }}
        />
      </div>
    </div>,
    document.body,
  )
}
