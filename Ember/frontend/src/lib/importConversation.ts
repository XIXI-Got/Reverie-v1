import { api, type ImportConversationPayload, type ImportConversationResult } from './api'

/** Shared importConversation payload builder (#38 single code path). */
export function buildImportConversationPayload(input: {
  text: string
  title?: string
  groupLabel?: string
  memoryGroupId?: string
  sourceRef?: string
  collection?: string
  conversationDate?: string
  dateRangeStart?: string
  dateRangeEnd?: string
  applySlice?: boolean
}): ImportConversationPayload {
  const body = input.text.trim()
  return {
    text: body,
    ...(input.title?.trim() ? { title: input.title.trim() } : {}),
    ...(input.memoryGroupId ? { memory_group_id: input.memoryGroupId } : {}),
    ...(!input.memoryGroupId && input.groupLabel?.trim()
      ? { memory_group_label: input.groupLabel.trim() }
      : {}),
    ...(input.sourceRef?.trim() ? { source_ref: input.sourceRef.trim() } : {}),
    ...(input.collection?.trim() ? { collection: input.collection.trim() } : {}),
    ...(input.conversationDate?.trim() ? { conversation_date: input.conversationDate.trim() } : {}),
    ...((input.dateRangeStart?.trim() || input.dateRangeEnd?.trim())
      ? {
          date_range: {
            start: input.dateRangeStart?.trim() || undefined,
            end: input.dateRangeEnd?.trim() || undefined,
          },
        }
      : {}),
    apply_slice: input.applySlice ?? true,
  }
}

export async function submitConversationImport(
  input: Parameters<typeof buildImportConversationPayload>[0],
): Promise<ImportConversationResult> {
  return api.importConversation(buildImportConversationPayload(input))
}
