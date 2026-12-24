import { useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { ChevronLeft, ChevronRight } from 'lucide-react'
import { apiClient } from '../../lib/api'
import { formatNumber, formatTime, relativeDay, shiftDay } from '../../lib/format'
import { queryKeys } from '../../lib/query-keys'
import type { Recap, RecapGroup } from '../../types/planner'
import { Alert } from '../../components/ui/alert'
import { Card, CardContent, CardHeader, CardTitle } from '../../components/ui/card'
import { Skeleton } from '../../components/ui/skeleton'

const VISIBLE_ITEMS = 5

/** What happened on a day. Opens on yesterday, and any other day can be chosen. */
export function RecapCard({ yesterday, today, timeZone }: { yesterday: Recap; today: string; timeZone: string }) {
  const [day, setDay] = useState<string | null>(null)
  const shown = day ?? yesterday.day
  const { data, isError } = useQuery<Recap>({
    queryKey: queryKeys.recap(shown),
    queryFn: () => apiClient<Recap>(`/api/brief/recap?day=${shown}`),
    enabled: shown !== yesterday.day,
  })
  const recap = shown === yesterday.day ? yesterday : data

  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-center justify-between gap-2">
        <CardTitle>{relativeDay(shown, today)}</CardTitle>
        <div className="flex items-center gap-1">
          <DayButton label="Previous day" onClick={() => setDay(shiftDay(shown, -1))}>
            <ChevronLeft className="h-4 w-4" aria-hidden="true" />
          </DayButton>
          <input
            type="date"
            aria-label="Choose a day"
            value={shown}
            max={today}
            onChange={(e) => e.target.value && setDay(e.target.value)}
            className="min-h-9 rounded-lg border border-border bg-surface px-2 text-xs text-ink tabular-nums focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
          />
          <DayButton label="Next day" disabled={shown >= today} onClick={() => setDay(shiftDay(shown, 1))}>
            <ChevronRight className="h-4 w-4" aria-hidden="true" />
          </DayButton>
        </div>
      </CardHeader>
      <CardContent className="space-y-4">
        {isError && <Alert variant="danger">Could not load this day.</Alert>}
        {!recap && !isError && <Skeleton className="h-24 w-full" />}
        {recap?.is_empty && (
          <p className="text-sm text-ink-muted">
            No job-search activity{recap.emails_read > 0 && `, ${formatNumber(recap.emails_read)} other emails read`}.
          </p>
        )}
        {recap?.groups.map((group) => (
          <Group key={`${shown}-${group.key}`} group={group} timeZone={timeZone} />
        ))}
      </CardContent>
    </Card>
  )
}

function Group({ group, timeZone }: { group: RecapGroup; timeZone: string }) {
  const [showAll, setShowAll] = useState(false)
  const items = showAll ? group.items : group.items.slice(0, VISIBLE_ITEMS)
  const hidden = group.items.length - items.length
  return (
    <section>
      <h3 className="flex items-baseline justify-between text-sm font-semibold text-ink">
        {group.label}
        <span className="text-xs font-medium text-ink-muted tabular-nums">{group.items.length}</span>
      </h3>
      <ul className="mt-1.5 space-y-1.5">
        {items.map((item, index) => (
          <li key={`${item.opportunity_id}-${index}`} className="flex items-baseline justify-between gap-3 text-sm">
            <span className="min-w-0">
              <Link
                to={`/opportunities/${item.opportunity_id}`}
                className="rounded font-medium text-ink hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
              >
                {item.company_name}
              </Link>
              <span className="block text-xs text-ink-secondary">{item.summary}</span>
            </span>
            <span className="shrink-0 text-xs text-ink-muted tabular-nums">{formatTime(item.at, timeZone)}</span>
          </li>
        ))}
      </ul>
      {hidden > 0 && (
        <button
          type="button"
          onClick={() => setShowAll(true)}
          className="mt-1.5 rounded text-xs font-medium text-primary hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary cursor-pointer"
        >
          Show {hidden} more
        </button>
      )}
    </section>
  )
}

function DayButton({
  label,
  disabled,
  onClick,
  children,
}: {
  label: string
  disabled?: boolean
  onClick: () => void
  children: ReactNode
}) {
  return (
    <button
      type="button"
      aria-label={label}
      disabled={disabled}
      onClick={onClick}
      className="inline-flex h-9 w-9 items-center justify-center rounded-lg text-ink-secondary transition-colors hover:bg-muted hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary disabled:cursor-not-allowed disabled:opacity-40 cursor-pointer"
    >
      {children}
    </button>
  )
}
