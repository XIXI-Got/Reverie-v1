const STORAGE_KEY = 'reverie-last-memory-group-id'

export function getLastMemoryGroupId(): string | null {
  try {
    return localStorage.getItem(STORAGE_KEY)
  } catch {
    return null
  }
}

export function setLastMemoryGroupId(groupId: string): void {
  try {
    localStorage.setItem(STORAGE_KEY, groupId)
  } catch {
    /* ignore */
  }
}
