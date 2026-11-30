import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { apiClient, registerUnauthorizedHandler, setCsrfToken } from '../lib/api'
import type { AuthStatus } from '../types/auth'
import { AuthContext } from './use-auth'

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient()
  const [auth, setAuth] = useState<AuthStatus | null>(null)
  const [isLoading, setIsLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const refreshAuth = useCallback(async () => {
    setIsLoading(true)
    try {
      const data = await apiClient<AuthStatus>('/api/auth/me')
      setAuth(data)
      setCsrfToken(data.csrf_token ?? null)
      setError(null)
    } catch (err: unknown) {
      setAuth(null)
      setCsrfToken(null)
      setError(err instanceof Error ? err.message : 'Unable to verify session')
    } finally {
      setIsLoading(false)
    }
  }, [])

  useEffect(() => {
    let active = true

    async function loadSession() {
      try {
        const data = await apiClient<AuthStatus>('/api/auth/me')
        if (!active) return
        setAuth(data)
        setCsrfToken(data.csrf_token ?? null)
        setError(null)
      } catch (err: unknown) {
        if (!active) return
        setAuth(null)
        setCsrfToken(null)
        setError(err instanceof Error ? err.message : 'Unable to verify session')
      } finally {
        if (active) {
          setIsLoading(false)
        }
      }
    }

    void loadSession()

    registerUnauthorizedHandler(() => {
      setAuth(null)
      setCsrfToken(null)
      queryClient.clear()
    })

    return () => {
      active = false
      registerUnauthorizedHandler(null)
    }
  }, [queryClient])

  const login = async (password: string, keepSignedIn = false) => {
    setError(null)
    try {
      const data = await apiClient<AuthStatus>('/api/auth/login', {
        method: 'POST',
        body: JSON.stringify({ password, keep_signed_in: keepSignedIn }),
      })
      setAuth(data)
      setCsrfToken(data.csrf_token ?? null)
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Authentication failed')
      throw err
    }
  }

  const logout = async () => {
    try {
      await apiClient('/api/auth/logout', { method: 'POST' })
    } finally {
      setAuth(null)
      setCsrfToken(null)
      queryClient.clear()
    }
  }

  return (
    <AuthContext.Provider
      value={{
        auth,
        isLoading,
        error,
        login,
        logout,
        refreshAuth,
      }}
    >
      {children}
    </AuthContext.Provider>
  )
}
