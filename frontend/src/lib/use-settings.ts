import { useQuery } from '@tanstack/react-query'
import type { SettingsData } from '../types/settings'
import { apiClient } from './api'
import { queryKeys } from './query-keys'

export function useSettings(): SettingsData | undefined {
  const { data } = useQuery<SettingsData>({
    queryKey: queryKeys.settings,
    queryFn: () => apiClient<SettingsData>('/api/settings'),
    staleTime: 30000,
  })
  return data
}
