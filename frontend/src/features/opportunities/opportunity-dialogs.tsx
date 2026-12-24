import { useState, type FormEvent, type ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiClient } from '../../lib/api'
import { queryKeys, refreshCareerData } from '../../lib/query-keys'
import { ALL_STATUS_OPTIONS, OUTCOME_META, ROUND_CATEGORY_META, SOURCE_OPTIONS, STAGE_META } from '../../lib/stage-meta'
import type { InterviewRoundCategory, Milestone, OpportunitySummary } from '../../types/career'
import type { InterviewOutcome } from '../../types/planner'
import { Alert } from '../../components/ui/alert'
import { Button } from '../../components/ui/button'
import { Dialog } from '../../components/ui/dialog'
import { Input } from '../../components/ui/input'
import { Select } from '../../components/ui/select'
import { Textarea } from '../../components/ui/textarea'

/** Save a form, refresh every view that shows the data, then close the dialog. */
function useSave<T>(path: string, onDone: (result: T) => void) {
  const queryClient = useQueryClient()
  return useMutation<T, Error, object>({
    mutationFn: (body) => apiClient<T>(path, { method: 'POST', body: JSON.stringify(body) }),
    onSuccess: async (result) => {
      await refreshCareerData(queryClient)
      onDone(result)
    },
  })
}

interface FormDialogProps {
  title: string
  description?: string
  submitLabel: string
  isPending: boolean
  /** False while a required choice is missing, which keeps the submit button off. */
  canSubmit?: boolean
  error: Error | null
  onSubmit: (data: Record<string, string>) => void
  onClose: () => void
  children: ReactNode
}

function FormDialog({
  title,
  description,
  submitLabel,
  isPending,
  canSubmit = true,
  error,
  onSubmit,
  onClose,
  children,
}: FormDialogProps) {
  const handleSubmit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (!canSubmit) return
    const data: Record<string, string> = {}
    new FormData(e.currentTarget).forEach((value, key) => {
      data[key] = String(value).trim()
    })
    onSubmit(data)
  }
  return (
    <Dialog title={title} description={description} onClose={onClose}>
      <form onSubmit={handleSubmit} className="space-y-4">
        {error && <Alert variant="danger">{error.message}</Alert>}
        {children}
        <div className="flex justify-end gap-2 pt-1">
          <Button variant="secondary" onClick={onClose} disabled={isPending}>
            Cancel
          </Button>
          <Button type="submit" disabled={!canSubmit} isLoading={isPending} loadingText="Saving…">
            {submitLabel}
          </Button>
        </div>
      </form>
    </Dialog>
  )
}

export function AddOpportunityDialog({ onClose }: { onClose: () => void }) {
  const navigate = useNavigate()
  const save = useSave<{ id: string }>('/api/career/opportunities', ({ id }) => {
    onClose()
    void navigate(`/opportunities/${id}`)
  })
  return (
    <FormDialog
      title="Add an opportunity"
      description="For anything that is not in your Gmail, such as a LinkedIn chat or a call."
      submitLabel="Add"
      isPending={save.isPending}
      error={save.error}
      onClose={onClose}
      onSubmit={(d) =>
        save.mutate({
          ...d,
          contact_name: d.contact_name || null,
          contact_email: d.contact_email || null,
          happened_on: d.happened_on || null,
        })
      }
    >
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <Input label="Company" name="company_name" required autoFocus />
        <Input label="Role" name="role_title" required />
        <Select label="How it started" name="source" defaultValue="linkedin" options={SOURCE_OPTIONS} />
        <Select
          label="Stage"
          name="status"
          defaultValue="applied"
          options={ALL_STATUS_OPTIONS.filter((o) => !['rejected', 'withdrawn'].includes(o.value))}
        />
        <Input label="Contact name" name="contact_name" hint="Optional" />
        <Input label="Contact email" name="contact_email" type="email" hint="Optional, needed for drafts" />
        <Input label="Started on" name="happened_on" type="date" hint="Leave empty for today" />
      </div>
      <Textarea label="Notes" name="notes" rows={3} />
    </FormDialog>
  )
}

export function LogContactDialog({ opportunityId, onClose }: { opportunityId: string; onClose: () => void }) {
  const save = useSave(`/api/career/opportunities/${opportunityId}/log`, onClose)
  return (
    <FormDialog
      title="Log contact outside Gmail"
      description="Relayn uses it to time your next follow-up."
      submitLabel="Save"
      isPending={save.isPending}
      error={save.error}
      onClose={onClose}
      onSubmit={(d) => save.mutate({ ...d, happened_on: d.happened_on || null })}
    >
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <Select
          label="Who wrote or called?"
          name="direction"
          options={[
            { value: 'out', label: 'I did' },
            { value: 'in', label: 'They did' },
          ]}
        />
        <Select
          label="Where"
          name="channel"
          options={[
            { value: 'linkedin', label: 'LinkedIn' },
            { value: 'whatsapp', label: 'WhatsApp' },
            { value: 'phone', label: 'Phone' },
            { value: 'email', label: 'Another email account' },
            { value: 'in_person', label: 'In person' },
            { value: 'other', label: 'Other' },
          ]}
        />
      </div>
      <Textarea label="What was said" name="note" rows={3} hint="A question here puts a reply on your list." />
      <Input label="Date" name="happened_on" type="date" hint="Leave empty for today" />
    </FormDialog>
  )
}

export function AddContactDialog({ opportunityId, onClose }: { opportunityId: string; onClose: () => void }) {
  const save = useSave(`/api/career/opportunities/${opportunityId}/contacts`, onClose)
  return (
    <FormDialog
      title="Add a contact"
      submitLabel="Add"
      isPending={save.isPending}
      error={save.error}
      onClose={onClose}
      onSubmit={(d) => save.mutate({ ...d, role: d.role || null })}
    >
      <Input label="Name" name="name" required autoFocus />
      <Input label="Email" name="email" type="email" required />
      <Input label="Role" name="role" placeholder="Recruiter, founder, hiring manager…" hint="Optional" />
    </FormDialog>
  )
}

export function AddMilestoneDialog({ opportunityId, onClose }: { opportunityId: string; onClose: () => void }) {
  const save = useSave(`/api/career/opportunities/${opportunityId}/milestones`, onClose)
  const [type, setType] = useState<Milestone['milestone_type']>('interview')
  const isInterview = type === 'interview'
  return (
    <FormDialog
      title="Add an interview or deadline"
      submitLabel="Add"
      isPending={save.isPending}
      error={save.error}
      onClose={onClose}
      onSubmit={(d) =>
        save.mutate({
          title: d.title,
          milestone_type: type,
          round_category: isInterview ? d.round_category : null,
          // The date fields use the browser's timezone, so convert them to an exact moment
          scheduled_at: isInterview ? new Date(d.when).toISOString() : null,
          scheduled_date: isInterview ? null : d.when,
          meeting_url: d.meeting_url || null,
        })
      }
    >
      <Select
        label="Type"
        value={type}
        onChange={(e) => setType(e.target.value as Milestone['milestone_type'])}
        options={[
          { value: 'interview', label: 'Interview' },
          { value: 'technical_assessment', label: 'Assignment or test' },
          { value: 'deadline', label: 'Other deadline' },
          { value: 'offer_response', label: 'Answer to an offer' },
        ]}
      />
      <Input label="Title" name="title" required placeholder={isInterview ? 'Round 2: system design' : 'Take-home'} />
      {isInterview && (
        <Select
          label="Round"
          name="round_category"
          defaultValue="technical_screen"
          options={(Object.entries(ROUND_CATEGORY_META) as Array<[InterviewRoundCategory, { label: string }]>).map(
            ([value, meta]) => ({ value, label: meta.label })
          )}
        />
      )}
      <Input
        key={type}
        label={isInterview ? 'Date and time' : 'Due date'}
        name="when"
        type={isInterview ? 'datetime-local' : 'date'}
        required
      />
      {isInterview && <Input label="Meeting link" name="meeting_url" type="url" hint="Optional" />}
    </FormDialog>
  )
}

export function OutcomeDialog({
  milestoneId,
  title,
  outcome,
  notes,
  onClose,
}: {
  milestoneId: string
  title: string
  outcome?: string | null
  notes?: string | null
  onClose: () => void
}) {
  const save = useSave(`/api/career/milestones/${milestoneId}/outcome`, onClose)
  const choices: InterviewOutcome[] = ['good', 'mixed', 'poor', 'did_not_happen']
  const [selected, setSelected] = useState<string | null>(outcome ?? null)
  return (
    <FormDialog
      title={title}
      description="Your notes help you prepare for the next round and spot weak topics."
      submitLabel="Save"
      isPending={save.isPending}
      canSubmit={selected !== null}
      error={save.error}
      onClose={onClose}
      onSubmit={(d) => save.mutate(d)}
    >
      <fieldset className="space-y-1.5">
        <legend className="text-sm font-medium text-ink">How did it go?</legend>
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          {choices.map((value) => (
            <label
              key={value}
              className="relative flex min-h-10 cursor-pointer items-center justify-center rounded-lg border border-border px-2 py-2 text-center text-sm text-ink transition-colors hover:bg-subtle has-checked:border-primary has-checked:bg-primary-tint has-checked:text-primary has-focus-visible:ring-2 has-focus-visible:ring-primary"
            >
              <input
                type="radio"
                name="outcome"
                value={value}
                checked={value === selected}
                onChange={() => setSelected(value)}
                className="sr-only"
              />
              {OUTCOME_META[value].label}
            </label>
          ))}
        </div>
      </fieldset>
      <Textarea
        label="Questions and topics"
        name="notes"
        rows={6}
        defaultValue={notes ?? ''}
        placeholder={'What did they ask?\nWhat was hard?\nWhat happens next?'}
      />
    </FormDialog>
  )
}

/** Pick another opportunity: to merge a duplicate, or to link a calendar event. */
function OpportunityPicker({
  excludeId,
  initialQuery = '',
  value,
  onChange,
}: {
  excludeId?: string
  initialQuery?: string
  value: string | null
  onChange: (id: string) => void
}) {
  const [query, setQuery] = useState(initialQuery)
  const { data: opportunities = [] } = useQuery<OpportunitySummary[]>({
    queryKey: queryKeys.opportunities,
    queryFn: () => apiClient<OpportunitySummary[]>('/api/career/opportunities'),
  })
  const needle = query.trim().toLowerCase()
  const matches = opportunities
    .filter((o) => o.id !== excludeId && `${o.company_name} ${o.role_title}`.toLowerCase().includes(needle))
    .slice(0, 30)

  return (
    <div className="space-y-2">
      <Input label="Find it" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Company or role" />
      <ul className="max-h-60 divide-y divide-border overflow-y-auto rounded-lg border border-border">
        {matches.length === 0 && <li className="px-3 py-4 text-sm text-ink-muted">Nothing found.</li>}
        {matches.map((o) => (
          <li key={o.id}>
            <label className="flex cursor-pointer items-center gap-3 px-3 py-2.5 text-sm hover:bg-subtle has-checked:bg-primary-tint">
              <input
                type="radio"
                name="opportunity"
                checked={value === o.id}
                onChange={() => onChange(o.id)}
                className="accent-primary"
              />
              <span className="min-w-0 flex-1">
                <span className="block truncate font-medium text-ink">{o.company_name}</span>
                <span className="block truncate text-xs text-ink-muted">
                  {o.role_title}, {STAGE_META[o.status]?.label ?? o.status}
                </span>
              </span>
            </label>
          </li>
        ))}
      </ul>
    </div>
  )
}

export function MergeDialog({
  opportunityId,
  companyName,
  onClose,
}: {
  opportunityId: string
  companyName: string
  onClose: () => void
}) {
  const save = useSave(`/api/career/opportunities/${opportunityId}/merge`, onClose)
  const [selected, setSelected] = useState<string | null>(null)
  return (
    <FormDialog
      title="Merge a duplicate"
      description="Its emails, rounds, tasks and contacts move here, and the duplicate is deleted. This cannot be undone."
      submitLabel="Merge"
      isPending={save.isPending}
      canSubmit={selected !== null}
      error={save.error}
      onClose={onClose}
      onSubmit={() => selected && save.mutate({ duplicate_id: selected })}
    >
      <OpportunityPicker
        excludeId={opportunityId}
        initialQuery={companyName}
        value={selected}
        onChange={setSelected}
      />
    </FormDialog>
  )
}

export function LinkEventDialog({
  eventId,
  title,
  onClose,
}: {
  eventId: string
  title: string
  onClose: () => void
}) {
  const save = useSave(`/api/calendar/events/${eventId}/link`, onClose)
  const [selected, setSelected] = useState<string | null>(null)
  return (
    <FormDialog
      title={title}
      description="Choose the opportunity. The event becomes one of its interview rounds."
      submitLabel="Link"
      isPending={save.isPending}
      canSubmit={selected !== null}
      error={save.error}
      onClose={onClose}
      onSubmit={() => selected && save.mutate({ opportunity_id: selected })}
    >
      <OpportunityPicker value={selected} onChange={setSelected} />
    </FormDialog>
  )
}
