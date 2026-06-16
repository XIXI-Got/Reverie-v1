const TOKEN_KEY = 'reverie_session_token'

function isCapacitorNative(): boolean {
  const cap = (window as Window & { Capacitor?: { isNativePlatform?: () => boolean } }).Capacitor
  return !!cap?.isNativePlatform?.()
}

export async function getAuthToken(): Promise<string | null> {
  if (isCapacitorNative()) {
    const { Preferences } = await import('@capacitor/preferences')
    const { value } = await Preferences.get({ key: TOKEN_KEY })
    return value
  }
  return localStorage.getItem(TOKEN_KEY)
}

export async function setAuthToken(token: string): Promise<void> {
  if (isCapacitorNative()) {
    const { Preferences } = await import('@capacitor/preferences')
    await Preferences.set({ key: TOKEN_KEY, value: token })
  } else {
    localStorage.setItem(TOKEN_KEY, token)
  }
}

export async function clearAuthToken(): Promise<void> {
  if (isCapacitorNative()) {
    const { Preferences } = await import('@capacitor/preferences')
    await Preferences.remove({ key: TOKEN_KEY })
  } else {
    localStorage.removeItem(TOKEN_KEY)
  }
}

async function authHeader(): Promise<Record<string, string>> {
  const token = await getAuthToken()
  return token ? { Authorization: `Bearer ${token}` } : {}
}

export { authHeader }
