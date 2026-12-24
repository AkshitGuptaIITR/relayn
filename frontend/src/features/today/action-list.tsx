import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import {
  CalendarClock,
  CalendarSearch,
  Check,
  FileCheck2,
  Flag,
  HandHeart,
  ListTodo,
  NotebookPen,
  Reply,
  Send,
  Target,
  Undo2,
  Video,
} from 'lucide-react'
import { apiClient } from '../../lib/api'
import { formatTime, sanitizeExternalUrl, shiftDay } from '../../lib/format'
import { refreshCareerData } from '../../lib/query-keys'
import type { ActionItem, ActionKind, DoneItem } from '../../types/planner'
import { Alert } from '../../components/ui/alert'
import { Button } from '../../components/ui/button'
import { Menu, type MenuItem } from '../../components/ui/menu'
import { DraftDialog, type DraftTarget } from '../followups/draft-dialog'
import { LinkEventDialog, OutcomeDialog } from '../opportunities/opportunity-dialogs'

const ICONS: Record<ActionKind, typeof Check> = {
  interview: CalendarClock,
  log: NotebookPen,
  deadline: Flag,
  reply: Reply,
  thank_you: HandHeart,
  follow_up: Send,
  task: ListTodo,
  link: CalendarSearch,
  review: FileCheck2,
  goal: Target,
}

const DONE_LABEL: Partial<Record<ActionKind, string>> = {
  deadline: 'Mark as submitted',
  reply: 'Mark as sent',
  thank_you: 'Mark as sent',
  follow_up: 'Mark as sent',
}
// These need an answer first, so a plain check mark would lose information
const NEEDS_INPUT = new Set<ActionKind>(['log', 'link', 'review'])
const IS_DRAFT = new Set<ActionKind>(['reply', 'thank_you', 'follow_up'])

type OpenDialog =
  | { type: 'draft'; target: DraftTarget }
  | { type: 'outcome'; item: ActionItem }
  | { type: 'link'; item: ActionItem }

export function ActionList({
  actions,
  doneToday,
  today,
  timeZone,
}: {
  actions: ActionItem[]
  doneToday: DoneItem[]
  today: string
  timeZone: string
}) {
  const queryClient = useQueryClient()
  const [dialog, setDialog] = useState<OpenDialog | null>(null)

  const decide = useMutation<
    unknown,
    Error,
    { item: Pick<ActionItem, 'key' | 'title'>; action: 'done' | 'dismissed' | 'snoozed' | 'reopen'; until?: string }
  >({
    mutationFn: ({ item, action, until }) =>
      apiClient('/api/brief/actions', {
        method: 'POST',
        body: JSON.stringify({ key: item.key, title: item.title, action, until }),
      }),
    onSuccess: () => refreshCareerData(queryClient),
  })
  const busyKey = decide.isPending ? decide.variables.item.key : null

  const menuFor = (item: ActionItem): MenuItem[] => {
    const snooze = (label: string, days: number): MenuItem => ({
      label,
      onSelect: () => decide.mutate({ item, action: 'snoozed', until: shiftDay(today, days) }),
    })
    const weekday = new Date(`${today}T12:00:00Z`).getUTCDay()
    const untilMonday = (8 - weekday) % 7 || 7
    return [
      snooze('Remind me tomorrow', 1),
      ...(untilMonday > 1 ? [snooze('Remind me on Monday', untilMonday)] : []),
      snooze('Remind me in a week', 7),
      { label: 'Remove from the list', onSelect: () => decide.mutate({ item, action: 'dismissed' }) },
    ]
  }

  const renderButton = (item: ActionItem) => {
    if (IS_DRAFT.has(item.kind) && item.opportunity_id) {
      const target = { opportunityId: item.opportunity_id, title: item.title }
      return (
        <Button variant="secondary" size="sm" onClick={() => setDialog({ type: 'draft', target })}>
          Draft
        </Button>
      )
    }
    if (item.kind === 'log') {
      return (
        <Button variant="secondary" size="sm" onClick={() => setDialog({ type: 'outcome', item })}>
          Add notes
        </Button>
      )
    }
    if (item.kind === 'link') {
      return (
        <Button variant="secondary" size="sm" onClick={() => setDialog({ type: 'link', item })}>
          Choose
        </Button>
      )
    }
    if (item.kind === 'review') {
      return (
        <Link to="/review" className={LINK_BUTTON}>
          Review
        </Link>
      )
    }
    const meeting = item.kind === 'interview' ? sanitizeExternalUrl(item.meeting_url) : null
    if (meeting) {
      return (
        <a href={meeting} target="_blank" rel="noopener noreferrer" className={LINK_BUTTON}>
          <Video className="h-3.5 w-3.5" aria-hidden="true" />
          Join
        </a>
      )
    }
    return null
  }

  return (
    <>
      {decide.isError && (
        <div className="p-4 pb-0">
          <Alert variant="danger">{decide.error.message}</Alert>
        </div>
      )}
      {actions.length === 0 ? (
        <p className="px-5 py-10 text-center text-sm text-ink-muted">
          Your list is empty. A good moment for a few new emails or some interview practice.
        </p>
      ) : (
        <ul className="divide-y divide-border">
          {actions.map((item) => {
            const Icon = ICONS[item.kind] ?? ListTodo
            const canCheck = !NEEDS_INPUT.has(item.kind)
            const doneLabel = DONE_LABEL[item.kind] ?? 'Mark as done'
            return (
              <li key={item.key} className="flex items-start gap-3 px-4 py-3.5 sm:px-5">
                {canCheck ? (
                  <button
                    type="button"
                    disabled={busyKey === item.key}
                    onClick={() => decide.mutate({ item, action: 'done' })}
                    aria-label={`${doneLabel}: ${item.title}`}
                    title={doneLabel}
                    className="group mt-0.5 inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full border border-border-strong text-transparent transition-colors hover:border-offer hover:text-offer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary disabled:opacity-50 cursor-pointer"
                  >
                    <Check className="h-3.5 w-3.5" aria-hidden="true" />
                  </button>
                ) : (
                  <span className="mt-0.5 h-6 w-6 shrink-0" aria-hidden="true" />
                )}
                <div className="flex min-w-0 flex-1 flex-col gap-2 sm:flex-row sm:items-start sm:justify-between sm:gap-4">
                  <div className="min-w-0 space-y-0.5">
                    <div className="flex items-start gap-2 text-sm font-medium text-ink">
                      <Icon className="mt-0.5 h-4 w-4 shrink-0 text-ink-muted" aria-hidden="true" />
                      <span>
                        {item.opportunity_id ? (
                          <Link
                            to={`/opportunities/${item.opportunity_id}`}
                            className="rounded hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
                          >
                            {item.title}
                          </Link>
                        ) : (
                          item.title
                        )}
                        {item.kind === 'interview' && item.starts_at && (
                          <span className="ml-1.5 font-semibold text-interview tabular-nums">
                            {formatTime(item.starts_at, timeZone)}
                          </span>
                        )}
                      </span>
                    </div>
                    <p className="pl-6 text-xs leading-relaxed text-ink-secondary">{item.reason}</p>
                  </div>
                  <div className="flex shrink-0 items-center gap-1 pl-6 sm:pl-0">
                    {renderButton(item)}
                    <Menu label={`More options for ${item.title}`} items={menuFor(item)} />
                  </div>
                </div>
              </li>
            )
          })}
        </ul>
      )}

      {doneToday.length > 0 && (
        <details className="border-t border-border">
          <summary className="cursor-pointer px-5 py-3 text-xs font-medium text-ink-secondary hover:text-ink">
            Handled today ({doneToday.length})
          </summary>
          <ul className="space-y-1 px-5 pb-4">
            {doneToday.map((item) => (
              <li key={item.key} className="flex items-center justify-between gap-3 text-sm text-ink-muted">
                <span className="min-w-0 truncate">
                  <span className={item.status === 'done' ? 'line-through' : undefined}>{item.title}</span>
                  {item.status !== 'done' && (item.status === 'snoozed' ? ' (reminder set)' : ' (removed)')}
                </span>
                <Button
                  variant="ghost"
                  size="sm"
                  disabled={busyKey === item.key}
                  leftIcon={<Undo2 className="h-3.5 w-3.5" />}
                  aria-label={`Put back: ${item.title}`}
                  onClick={() => decide.mutate({ item, action: 'reopen' })}
                >
                  Undo
                </Button>
              </li>
            ))}
          </ul>
        </details>
      )}

      {dialog?.type === 'draft' && <DraftDialog target={dialog.target} onClose={() => setDialog(null)} />}
      {dialog?.type === 'outcome' && dialog.item.milestone_id && (
        <OutcomeDialog
          milestoneId={dialog.item.milestone_id}
          title={dialog.item.title}
          onClose={() => setDialog(null)}
        />
      )}
      {dialog?.type === 'link' && dialog.item.calendar_event_id && (
        <LinkEventDialog
          eventId={dialog.item.calendar_event_id}
          title={dialog.item.title}
          onClose={() => setDialog(null)}
        />
      )}
    </>
  )
}

const LINK_BUTTON =
  'inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-border bg-surface px-3 py-1.5 text-xs font-medium text-ink transition-colors hover:border-border-strong hover:bg-subtle focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary'
