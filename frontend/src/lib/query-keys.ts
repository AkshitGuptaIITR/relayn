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
} as const
