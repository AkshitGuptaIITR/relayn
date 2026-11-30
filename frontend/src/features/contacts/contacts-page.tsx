import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { ExternalLink, Mail, RefreshCw, Search, Users, X } from 'lucide-react'
import { useAuth } from '../../app/use-auth'
import { apiClient } from '../../lib/api'
import { formatDate, formatNumber, sanitizeExternalUrl } from '../../lib/format'
import { queryKeys } from '../../lib/query-keys'
import { STAGE_META } from '../../lib/stage-meta'
import type { ContactDirectoryItem } from '../../types/career'
import { Alert } from '../../components/ui/alert'
import { Badge } from '../../components/ui/badge'
import { Button } from '../../components/ui/button'
import { Card, CardContent } from '../../components/ui/card'
import { EmptyState } from '../../components/ui/empty-state'
import { Input } from '../../components/ui/input'
import { Skeleton } from '../../components/ui/skeleton'

export function ContactsPage() {
  const { auth } = useAuth()
  const timeZone = auth?.timezone || 'UTC'
  const [searchQuery, setSearchQuery] = useState('')

  const {
    data: contacts = [],
    isLoading,
    isError,
    error,
    refetch,
  } = useQuery<ContactDirectoryItem[]>({
    queryKey: queryKeys.contacts,
    queryFn: () => apiClient<ContactDirectoryItem[]>('/api/career/contacts'),
    refetchInterval: 15000,
  })

  const filtered = useMemo(() => {
    const q = searchQuery.trim().toLowerCase()
    if (!q) return contacts
    return contacts.filter((c) => {
      const oppText = c.opportunities.map((o) => `${o.company_name} ${o.role_title}`).join(' ')
      const haystack = [c.name, c.email, c.company_name ?? '', c.role ?? '', oppText]
        .join(' ')
        .toLowerCase()
      return haystack.includes(q)
    })
  }, [contacts, searchQuery])

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-ink text-balance">
            Recruiters & Contacts
          </h1>
          <p className="mt-1 text-sm text-ink-muted">
            Hiring managers, technical recruiters, and referrals discovered across your threads.
          </p>
        </div>
        <span className="text-xs text-ink-muted tabular-nums">
          {formatNumber(filtered.length)} contact{filtered.length === 1 ? '' : 's'}
        </span>
      </div>

      <div className="max-w-md">
        <Input
          aria-label="Search contacts"
          placeholder="Search name, email, company, or role…"
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          leftSlot={<Search className="h-4 w-4" />}
          rightSlot={
            searchQuery ? (
              <button
                type="button"
                aria-label="Clear contact search"
                onClick={() => setSearchQuery('')}
                className="inline-flex h-7 w-7 items-center justify-center rounded text-ink-muted hover:text-ink hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary cursor-pointer"
              >
                <X className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            ) : undefined
          }
        />
      </div>

      {isLoading && (
        <div className="space-y-3" role="status" aria-live="polite" aria-label="Loading contacts">
          <Skeleton className="h-24 w-full" />
          <Skeleton className="h-24 w-full" />
          <Skeleton className="h-24 w-full" />
        </div>
      )}

      {isError && (
        <Alert
          variant="danger"
          title="Could not load contacts"
          action={
            <Button
              variant="secondary"
              size="sm"
              onClick={() => void refetch()}
              leftIcon={<RefreshCw className="h-3.5 w-3.5" />}
            >
              Retry
            </Button>
          }
        >
          {error instanceof Error ? error.message : 'Unable to load recruiter contacts.'}
        </Alert>
      )}

      {!isLoading && !isError && filtered.length === 0 && (
        <EmptyState
          icon={<Users className="h-5 w-5" />}
          title={
            contacts.length === 0
              ? 'No recruiter contacts discovered yet'
              : 'No contacts match your search'
          }
          description={
            contacts.length === 0
              ? 'Sync your mailbox from Overview to extract recruiters, hiring managers, and referral contacts.'
              : 'Clear your search query to view all extracted contacts.'
          }
          action={
            searchQuery ? (
              <Button variant="secondary" onClick={() => setSearchQuery('')}>
                Clear search
              </Button>
            ) : (
              <Link
                to="/"
                className="inline-flex min-h-10 items-center justify-center rounded-lg bg-primary px-4 py-2 text-sm font-medium text-white hover:bg-primary-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
              >
                Go to Overview
              </Link>
            )
          }
        />
      )}

      {!isLoading && !isError && filtered.length > 0 && (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {filtered.map((contact) => {
            const safeLinkedin = sanitizeExternalUrl(contact.linkedin_url)

            return (
              <Card key={contact.id}>
                <CardContent className="space-y-4">
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0 space-y-1">
                      <h2 className="truncate text-base font-semibold text-ink">{contact.name}</h2>
                      <div className="text-xs text-ink-secondary">
                        {contact.company_name || 'Independent / Unassigned'}
                        {contact.company_domain ? ` · ${contact.company_domain}` : ''}
                      </div>
                    </div>
                    <Badge variant="neutral">{contact.role || 'Recruiter'}</Badge>
                  </div>

                  <div className="flex flex-wrap items-center gap-3 text-xs">
                    <a
                      href={`mailto:${contact.email}`}
                      className="inline-flex items-center gap-1.5 font-medium text-primary hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary rounded"
                    >
                      <Mail className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>{contact.email}</span>
                    </a>
                    {safeLinkedin && (
                      <a
                        href={safeLinkedin}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-1 font-medium text-ink-secondary hover:text-ink"
                      >
                        <span>LinkedIn</span>
                        <ExternalLink className="h-3 w-3" aria-hidden="true" />
                      </a>
                    )}
                    {contact.last_interaction_at && (
                      <span className="ml-auto text-ink-muted tabular-nums">
                        Last active {formatDate(contact.last_interaction_at, timeZone)}
                      </span>
                    )}
                  </div>

                  {contact.opportunities.length > 0 && (
                    <div className="space-y-2 border-t border-border pt-3">
                      <div className="text-xs font-medium text-ink-muted">
                        Linked Opportunities
                      </div>
                      <ul className="space-y-1.5">
                        {contact.opportunities.map((opp) => {
                          const stage = STAGE_META[opp.status] ?? {
                            label: opp.status,
                            variant: 'neutral' as const,
                          }
                          return (
                            <li key={opp.id} className="flex items-center justify-between gap-2">
                              <Link
                                to={`/opportunities/${opp.id}`}
                                className="min-w-0 truncate text-xs font-medium text-ink hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary rounded"
                              >
                                {opp.company_name} — {opp.role_title}
                              </Link>
                              <Badge variant={stage.variant} dot>
                                {stage.label}
                              </Badge>
                            </li>
                          )
                        })}
                      </ul>
                    </div>
                  )}
                </CardContent>
              </Card>
            )
          })}
        </div>
      )}
    </div>
  )
}
