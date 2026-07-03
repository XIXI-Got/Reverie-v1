import { ChatMemoryImportPanel } from '../ChatMemoryImportPanel'

export function ImportPanel({
  onClose,
  onImported,
}: {
  onClose: () => void
  onImported: (groupId: string, label: string) => void
}) {
  return (
    <ChatMemoryImportPanel
      onClose={onClose}
      onImported={onImported}
    />
  )
}
