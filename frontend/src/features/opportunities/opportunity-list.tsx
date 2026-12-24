import { useMemo } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import {
  Briefcase,
  ChevronRight,
  Clock,
  LayoutGrid,
  MapPin,
  RefreshCw,
  Search,
  Table2,
  Video,
  X,
} from 'lucide-react'
import { useAuth } from '../../app/use-auth'
import { apiClient } from '../../lib/api'
import { cn } from '../../lib/cn'
import { formatDate, formatNumber } from '../../lib/format'
import { queryKeys } from '../../lib/query-keys'
import { ALL_STATUS_OPTIONS, SOURCE_LABELS, SOURCE_OPTIONS, STAGE_META } from '../../lib/stage-meta'
import type { OpportunitySummary } from '../../types/career'
import { Alert } from '../../components/ui/alert'
import { Badge } from '../../components/ui/badge'
import { Button } from '../../components/ui/button'
import { DataTable, type DataTableColumn } from '../../components/ui/data-table'
import { EmptyState } from '../../components/ui/empty-state'
import { Input } from '../../components/ui/input'
import { Select } from '../../components/ui/select'
import { Skeleton } from '../../components/ui/skeleton'

type TypeTab = 'all' | 'application' | 'lead'
type ViewMode = 'table' | 'cards'

export function OpportunityList() {
  const { auth } = useAuth()
  const timeZone = auth?.timezone || 'UTC'
  const [searchParams, setSearchParams] = useSearchParams()

  const activeType = (searchParams.get('type') as TypeTab) || 'all'
  const activeStatus = searchParams.get('status') || 'all'
  const activeSource = searchParams.get('source') || 'all'
  const searchQuery = searchParams.get('q') || ''
  const viewMode = (searchParams.get('view') as ViewMode) || 'table'

  const {
    data: opportunities = [],
    isLoading,
    isError,
    error,
    refetch,
  } = useQuery<OpportunitySummary[]>({
    queryKey: queryKeys.opportunities,
    queryFn: () => apiClient<OpportunitySummary[]>('/api/career/opportunities'),
    refetchInterval: 10000,
  })

  const updateParam = (key: string, value: string, defaultValue: string) => {
    const next = new URLSearchParams(searchParams)
    if (!value || value === defaultValue) {
      next.delete(key)
    } else {
      next.set(key, value)
    }
    setSearchParams(next, { replace: true })
  }

  const clearAllFilters = () => {
    const next = new URLSearchParams(searchParams)
    next.delete('type')
    next.delete('status')
    next.delete('source')
    next.delete('q')
    setSearchParams(next, { replace: true })
  }

  const typeCounts = useMemo(() => {
    let applications = 0
    let leads = 0
    for (const opp of opportunities) {
      if (opp.opportunity_type === 'lead') leads++
      else applications++
    }
    return { all: opportunities.length, application: applications, lead: leads }
  }, [opportunities])

  const filtered = useMemo(() => {
    const q = searchQuery.trim().toLowerCase()
    return opportunities.filter((opp) => {
      if (activeType !== 'all' && opp.opportunity_type !== activeType) return false

      if (activeSource !== 'all' && (opp.source ?? 'other') !== activeSource) return false

      if (activeStatus === 'active') {
        if (['rejected', 'withdrawn'].includes(opp.status)) return false
      } else if (activeStatus === 'interviews') {
        if (!['screening', 'assessment', 'interviewing'].includes(opp.status)) return false
      } else if (activeStatus !== 'all' && opp.status !== activeStatus) {
        return false
      }

      if (q) {
        const haystack = [
          opp.company_name,
          opp.company_domain ?? '',
          opp.role_title,
          opp.location ?? '',
          opp.status,
        ]
          .join(' ')
          .toLowerCase()
        if (!haystack.includes(q)) return false
      }

      return true
    })
  }, [opportunities, activeType, activeStatus, activeSource, searchQuery])

  const hasActiveFilters =
    activeType !== 'all' || activeStatus !== 'all' || activeSource !== 'all' || searchQuery.trim() !== ''

  const columns: DataTableColumn<OpportunitySummary>[] = [
    {
      key: 'company',
      header: 'Company & Role',
      sortValue: (row) => `${row.company_name} ${row.role_title}`.toLowerCase(),
      render: (row) => (
        <div className="min-w-0">
          <Link
            to={`/opportunities/${row.id}`}
            className="font-semibold text-ink hover:text-primary transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary rounded"
          >
            {row.company_name}
          </Link>
          <div className="mt-0.5 text-xs text-ink-secondary">{row.role_title}</div>
          {row.company_domain && (
            <div className="mt-0.5 text-xs text-ink-muted">{row.company_domain}</div>
          )}
        </div>
      ),
    },
    {
      key: 'source',
      header: 'Channel',
      sortValue: (row) => SOURCE_LABELS[row.source ?? 'other'],
      render: (row) => (
        <span className="text-xs font-medium text-ink-secondary">{SOURCE_LABELS[row.source ?? 'other']}</span>
      ),
    },
    {
      key: 'stage',
      header: 'Stage',
      sortValue: (row) => STAGE_META[row.status]?.rank ?? 99,
      render: (row) => {
        const meta = STAGE_META[row.status] ?? { label: row.status, variant: 'neutral' as const }
        return (
          <Badge variant={meta.variant} dot>
            {meta.label}
          </Badge>
        )
      },
    },
    {
      key: 'details',
      header: 'Location & Comp',
      render: (row) => (
        <div className="space-y-0.5 text-xs text-ink-secondary">
          {row.location && <div>{row.location}</div>}
          {row.salary_text && <div className="font-medium text-offer">{row.salary_text}</div>}
          {!row.location && !row.salary_text && <span className="text-ink-muted">—</span>}
        </div>
      ),
    },
    {
      key: 'next',
      header: 'Action / Rounds',
      render: (row) => (
        <div className="flex flex-wrap items-center gap-2 text-xs tabular-nums">
          {row.upcoming_interviews_count > 0 && (
            <Badge variant="interview" dot>
              {formatNumber(row.upcoming_interviews_count)} round
              {row.upcoming_interviews_count === 1 ? '' : 's'}
            </Badge>
          )}
          {row.pending_follow_ups_count > 0 && (
            <Badge variant="warning" dot>
              {formatNumber(row.pending_follow_ups_count)} follow-up
              {row.pending_follow_ups_count === 1 ? '' : 's'}
            </Badge>
          )}
          {row.upcoming_interviews_count === 0 && row.pending_follow_ups_count === 0 && (
            <span className="text-ink-muted">—</span>
          )}
        </div>
      ),
    },
    {
      key: 'activity',
      header: 'Last Activity',
      align: 'right',
      sortValue: (row) => new Date(row.last_activity_at).getTime(),
      render: (row) => (
        <div className="flex items-center justify-end gap-3">
          <span className="text-xs text-ink-muted tabular-nums">
            {formatDate(row.last_activity_at, timeZone)}
          </span>
          <Link
            to={`/opportunities/${row.id}`}
            aria-label={`Open ${row.company_name} ${row.role_title}`}
            className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-ink-muted hover:bg-muted hover:text-primary transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
          >
            <ChevronRight className="h-4 w-4" aria-hidden="true" />
          </Link>
        </div>
      ),
    },
  ]

  return (
    <div className="space-y-5">
      {/* Applications vs Leads Segmented Tabs + View Toggle */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div role="tablist" aria-label="Opportunity type" className="inline-flex rounded-lg border border-border bg-rail p-1 self-start">
          {(
            [
              { key: 'all', label: 'All Tracked', count: typeCounts.all },
              { key: 'application', label: 'Applications', count: typeCounts.application },
              { key: 'lead', label: 'Leads', count: typeCounts.lead },
            ] as const
          ).map((tab) => {
            const isSelected = activeType === tab.key
            return (
              <button
                key={tab.key}
                type="button"
                role="tab"
                aria-selected={isSelected}
                onClick={() => updateParam('type', tab.key, 'all')}
                className={cn(
                  'inline-flex min-h-9 items-center gap-2 rounded-md px-3 py-1.5 text-xs font-medium transition-colors cursor-pointer',
                  'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary',
                  isSelected
                    ? 'bg-surface text-ink border border-border'
                    : 'text-ink-secondary hover:text-ink border border-transparent'
                )}
              >
                <span>{tab.label}</span>
                <span className="text-ink-muted tabular-nums">{formatNumber(tab.count)}</span>
              </button>
            )
          })}
        </div>

        <div className="inline-flex rounded-lg border border-border bg-surface p-1 self-start sm:self-auto">
          <button
            type="button"
            aria-pressed={viewMode === 'table'}
            onClick={() => updateParam('view', 'table', 'table')}
            className={cn(
              'inline-flex min-h-8 items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition-colors cursor-pointer',
              'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary',
              viewMode === 'table'
                ? 'bg-muted text-ink'
                : 'text-ink-secondary hover:text-ink'
            )}
          >
            <Table2 className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Table</span>
          </button>
          <button
            type="button"
            aria-pressed={viewMode === 'cards'}
            onClick={() => updateParam('view', 'cards', 'table')}
            className={cn(
              'inline-flex min-h-8 items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition-colors cursor-pointer',
              'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary',
              viewMode === 'cards'
                ? 'bg-muted text-ink'
                : 'text-ink-secondary hover:text-ink'
            )}
          >
            <LayoutGrid className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Cards</span>
          </button>
        </div>
      </div>

      {/* Search & Stage Filters */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-12 sm:items-end">
        <div className="sm:col-span-4">
          <Input
            aria-label="Search opportunities"
            placeholder="Search company, role, location, or domain…"
            value={searchQuery}
            onChange={(e) => updateParam('q', e.target.value, '')}
            leftSlot={<Search className="h-4 w-4" />}
            rightSlot={
              searchQuery ? (
                <button
                  type="button"
                  aria-label="Clear search"
                  onClick={() => updateParam('q', '', '')}
                  className="inline-flex h-7 w-7 items-center justify-center rounded text-ink-muted hover:text-ink hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary cursor-pointer"
                >
                  <X className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
              ) : undefined
            }
          />
        </div>

        <div className="sm:col-span-3">
          <Select
            aria-label="Filter by channel"
            value={activeSource}
            onChange={(e) => updateParam('source', e.target.value, 'all')}
            options={[{ value: 'all', label: 'All channels' }, ...SOURCE_OPTIONS]}
          />
        </div>

        <div className="sm:col-span-3">
          <Select
            aria-label="Filter by stage"
            value={activeStatus}
            onChange={(e) => updateParam('status', e.target.value, 'all')}
            options={[
              { value: 'all', label: 'All stages' },
              { value: 'active', label: 'Active pipeline' },
              { value: 'interviews', label: 'In screening / interviews' },
              ...ALL_STATUS_OPTIONS,
            ]}
          />
        </div>

        <div className="sm:col-span-2 flex items-center justify-between sm:justify-end gap-2">
          {hasActiveFilters ? (
            <Button variant="ghost" size="sm" onClick={clearAllFilters} className="w-full sm:w-auto">
              Reset filters
            </Button>
          ) : (
            <span className="text-xs text-ink-muted tabular-nums py-2">
              {formatNumber(filtered.length)} shown
            </span>
          )}
        </div>
      </div>

      {isLoading && (
        <div className="space-y-3" role="status" aria-live="polite" aria-label="Loading opportunities">
          <Skeleton className="h-12 w-full" />
          <Skeleton className="h-16 w-full" />
          <Skeleton className="h-16 w-full" />
          <Skeleton className="h-16 w-full" />
        </div>
      )}

      {isError && (
        <Alert
          variant="danger"
          title="Could not load opportunities"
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
          {error instanceof Error ? error.message : 'Unable to fetch your career pipeline.'}
        </Alert>
      )}

      {!isLoading && !isError && filtered.length === 0 && (
        <EmptyState
          icon={<Briefcase className="h-5 w-5" />}
          title={
            opportunities.length === 0
              ? 'No opportunities discovered yet'
              : 'No opportunities match these filters'
          }
          description={
            opportunities.length === 0
              ? 'Sync your mailbox from Today or configure Gmail in Settings to populate your pipeline.'
              : 'Clear or adjust your search query and stage filter to view tracked roles.'
          }
          action={
            hasActiveFilters ? (
              <Button variant="secondary" onClick={clearAllFilters}>
                Clear all filters
              </Button>
            ) : (
              <Link
                to="/"
                className="inline-flex min-h-10 items-center justify-center rounded-lg bg-primary px-4 py-2 text-sm font-medium text-white hover:bg-primary-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
              >
                Go to Today
              </Link>
            )
          }
        />
      )}

      {!isLoading && !isError && filtered.length > 0 && viewMode === 'table' && (
        <DataTable
          rows={filtered}
          columns={columns}
          getRowKey={(row) => row.id}
          caption="Software engineering opportunities pipeline"
          initialSortKey="activity"
          initialSortDirection="desc"
        />
      )}

      {!isLoading && !isError && filtered.length > 0 && viewMode === 'cards' && (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
          {filtered.map((opp) => {
            const meta = STAGE_META[opp.status] ?? { label: opp.status, variant: 'neutral' as const }

            return (
              <Link
                key={opp.id}
                to={`/opportunities/${opp.id}`}
                className="group flex flex-col justify-between rounded-xl border border-border bg-surface p-5 transition-colors hover:border-border-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
              >
                <div>
                  <div className="mb-3 flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <h2 className="truncate text-sm font-semibold text-ink group-hover:text-primary transition-colors">
                        {opp.company_name}
                      </h2>
                      <p className="mt-0.5 text-xs text-ink-muted">
                        {SOURCE_LABELS[opp.source ?? 'other']}
                        {opp.company_domain ? ` · ${opp.company_domain}` : ''}
                      </p>
                    </div>
                    <Badge variant={meta.variant} dot>
                      {meta.label}
                    </Badge>
                  </div>

                  <div className="mb-3 text-sm font-medium text-ink">{opp.role_title}</div>

                  <div className="space-y-1 text-xs text-ink-secondary mb-4">
                    {opp.salary_text && (
                      <div className="font-medium text-offer">{opp.salary_text}</div>
                    )}
                    {opp.location && (
                      <div className="flex items-center gap-1 text-ink-muted">
                        <MapPin className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                        <span className="truncate">{opp.location}</span>
                      </div>
                    )}
                  </div>
                </div>

                <div className="flex items-center justify-between gap-2 border-t border-border pt-3 text-xs text-ink-muted tabular-nums">
                  <div className="flex flex-wrap items-center gap-2.5">
                    {opp.upcoming_interviews_count > 0 && (
                      <span className="inline-flex items-center gap-1 font-medium text-interview">
                        <Video className="h-3.5 w-3.5" aria-hidden="true" />
                        {formatNumber(opp.upcoming_interviews_count)} round
                        {opp.upcoming_interviews_count === 1 ? '' : 's'}
                      </span>
                    )}
                    {opp.pending_follow_ups_count > 0 && (
                      <span className="inline-flex items-center gap-1 font-medium text-warning">
                        <Clock className="h-3.5 w-3.5" aria-hidden="true" />
                        {formatNumber(opp.pending_follow_ups_count)} task
                        {opp.pending_follow_ups_count === 1 ? '' : 's'}
                      </span>
                    )}
                    {opp.upcoming_interviews_count === 0 && opp.pending_follow_ups_count === 0 && (
                      <span>{formatDate(opp.last_activity_at, timeZone)}</span>
                    )}
                  </div>

                  <span className="inline-flex items-center gap-0.5 font-medium text-primary">
                    Open
                    <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
                  </span>
                </div>
              </Link>
            )
          })}
        </div>
      )}
    </div>
  )
}
