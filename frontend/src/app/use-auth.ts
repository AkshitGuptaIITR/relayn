import { createContext, useContext } from 'react'
import type { AuthStatus } from '../types/auth'

export interface AuthContextType {
  auth: AuthStatus | null
  isLoading: boolean
  error: string | null
  login: (password: string, keepSignedIn?: boolean) => Promise<void>
  logout: () => Promise<void>
  refreshAuth: () => Promise<void>
}

export const AuthContext = createContext<AuthContextType | null>(null)

export function useAuth(): AuthContextType {
  const context = useContext(AuthContext)
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider')
  }
  return context
}
