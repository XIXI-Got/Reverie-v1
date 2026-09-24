import type { ChatMessage } from './api'

export function normalizeChatContent(content: string | undefined): string {
  return (content || '').replace(/\n\n\[meta·t=[^\]]+\]\s*$/, '').trim()
}

export function isOptimisticMessageId(id: string): boolean {
  return id.startsWith('local-') || id.startsWith('asst-')
}

function pickRicher(local: ChatMessage, remote: ChatMessage): ChatMessage {
  const localText = normalizeChatContent(local.content)
  const remoteText = normalizeChatContent(remote.content)
  const content = localText.length >= remoteText.length ? (local.content || remote.content) : remote.content
  return {
    ...remote,
    id: local.id,
    content,
    thinking: local.thinking || remote.thinking,
    trace: (remote.trace?.length ? remote.trace : local.trace),
    memory_refs: remote.memory_refs?.length ? remote.memory_refs : local.memory_refs,
    tool_actions: remote.tool_actions?.length ? remote.tool_actions : local.tool_actions,
    timing: remote.timing || local.timing,
  }
}

/** Merge a server snapshot onto the on-screen list without remounting sent bubbles. */
export function mergeConversationMessages(
  server: ChatMessage[],
  prev: ChatMessage[],
): ChatMessage[] {
  if (server.length === 0 && prev.length > 0) return prev
  if (prev.length === 0) return server

  const used = new Set<number>()
  const out: ChatMessage[] = []
  let cursor = 0

  for (const local of prev) {
    let matchAt = -1
    for (let i = cursor; i < server.length; i++) {
      const remote = server[i]
      const sameId = remote.id === local.id
      const sameBody =
        remote.role === local.role
        && normalizeChatContent(remote.content) === normalizeChatContent(local.content)
        && normalizeChatContent(local.content) !== ''
      if (sameId || sameBody) {
        matchAt = i
        break
      }
    }
    if (matchAt >= 0) {
      used.add(matchAt)
      cursor = matchAt + 1
      out.push(pickRicher(local, server[matchAt]))
    } else {
      // Keep unmatched local rows (including just-committed assistant with a server id).
      out.push(local)
    }
  }

  for (let i = 0; i < server.length; i++) {
    if (!used.has(i)) out.push(server[i])
  }
  return out
}
