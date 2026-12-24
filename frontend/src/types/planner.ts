import type { OpportunityStatus } from './career'

export type ActionKind =
  | 'interview'
  | 'log'
  | 'deadline'
  | 'reply'
  | 'thank_you'
  | 'follow_up'
  | 'task'
  | 'link'
  | 'review'
  | 'goal'

export type NudgeKind = 'reply' | 'thank_you' | 'follow_up' | 'last_follow_up'
export type NudgeState = 'now' | 'later' | 'needs_contact' | 'quiet'

export type OpportunitySource =
  | 'cold_email'
  | 'linkedin'
  | 'company_site'
  | 'job_board'
  | 'recruiter'
  | 'referral'
  | 'other'

export interface RecapItem {
  opportunity_id?: string | null
  company_name: string
  role_title: string
  summary: string
  at: string
  thread_url?: string | null
}

export interface RecapGroup {
  key: string
  label: string
  items: RecapItem[]
}

export interface Recap {
  day: string
  groups: RecapGroup[]
  emails_read: number
  is_empty: boolean
}

export interface ScheduleItem {
  id: string
  title: string
  starts_at?: string | null
  day: string
  kind: 'interview' | 'deadline'
  is_past: boolean
  opportunity_id?: string | null
  milestone_id?: string | null
  calendar_event_id?: string | null
  company_name?: string | null
  role_title?: string | null
  round_category?: string | null
  meeting_url?: string | null
  prep_notes?: string | null
}

export interface ActionItem {
  key: string
  kind: ActionKind
  title: string
  reason: string
  priority: number
  due_on?: string | null
  opportunity_id?: string | null
  milestone_id?: string | null
  calendar_event_id?: string | null
  company_name?: string | null
  role_title?: string | null
  starts_at?: string | null
  meeting_url?: string | null
  thread_url?: string | null
  contact_name?: string | null
}

export interface DoneItem {
  key: string
  title: string
  status: 'done' | 'dismissed' | 'snoozed'
  at: string
}

export interface WeekStat {
  key: string
  label: string
  count: number
  previous: number
  goal?: number | null
}

export interface ChannelStats {
  source: OpportunitySource
  label: string
  total: number
  active: number
  moved_forward: number
  calls: number
  offers: number
  call_rate: number
}

export interface Brief {
  day: string
  timezone: string
  generated_at: string
  headline: string
  recap: Recap
  schedule: ScheduleItem[]
  actions: ActionItem[]
  done_today: DoneItem[]
  nudges_now: number
  nudges_later: number
  week: WeekStat[]
  insights: string[]
  channels: ChannelStats[]
  freshness: {
    last_synced_at?: string | null
    calendar_state: 'connected' | 'not_connected' | 'error' | 'demo'
    waiting_emails: number
    failed_jobs: number
    warnings: string[]
    ai_paused_until?: string | null
    ai_pause_is_daily: boolean
  }
}

export interface Nudge {
  opportunity_id: string
  company_name: string
  role_title: string
  status: OpportunityStatus
  source?: OpportunitySource | null
  state: NudgeState
  kind: NudgeKind
  due_on: string
  reason: string
  last_contact_at?: string | null
  follow_ups_sent: number
  is_cold: boolean
  contact?: { id?: string | null; name: string; email: string } | null
  thread_url?: string | null
}

export interface Draft {
  kind: NudgeKind
  to?: string | null
  subject: string
  body: string
  thread_url?: string | null
  compose_url?: string | null
  written_by: 'template' | 'ai'
  notice?: string | null
}

export type InterviewOutcome = 'good' | 'mixed' | 'poor' | 'did_not_happen'
export type MilestoneOutcome = InterviewOutcome | 'submitted'
