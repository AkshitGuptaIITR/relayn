import type { QueryClient } from '@tanstack/react-query'

export const queryKeys = {
  auth: ['auth'] as const,
  settings: ['settings'] as const,
  syncStatus: ['sync-status'] as const,
  opportunities: ['opportunities'] as const,
  opportunity: (id: string) => ['opportunity', id] as const,
  followUps: ['follow-ups'] as const,
  contacts: ['contacts'] as const,
  reviewProposals: ['review-proposals'] as const,
  analyticsFunnel: ['analytics-funnel'] as const,
  brief: ['brief'] as const,
  recap: (day: string) => ['recap', day] as const,
  nudges: ['nudges'] as const,
} as const

/** Refresh every view that shows career data. Most edits change several of them at once. */
export function refreshCareerData(client: QueryClient): Promise<void> {
  const settingsKeys: readonly string[] = ['auth', 'settings']
  return client.invalidateQueries({
    predicate: (query) => !settingsKeys.includes(String(query.queryKey[0])),
  })
}
