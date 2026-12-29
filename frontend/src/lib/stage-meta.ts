import type { BadgeVariant } from '../components/ui/badge'
import type { InterviewRoundCategory, OpportunityStatus, OpportunityType } from '../types/career'
import type { MilestoneOutcome, OpportunitySource } from '../types/planner'

export const STAGE_META: Record<
  OpportunityStatus,
  { label: string; variant: BadgeVariant; rank: number }
> = {
  lead: { label: 'Lead', variant: 'neutral', rank: 1 },
  applied: { label: 'Applied', variant: 'neutral', rank: 2 },
  screening: { label: 'Screening', variant: 'primary', rank: 3 },
  assessment: { label: 'Assessment / OA', variant: 'primary', rank: 4 },
  interviewing: { label: 'Interviewing', variant: 'interview', rank: 5 },
  offer: { label: 'Offer', variant: 'offer', rank: 6 },
  no_reply: { label: 'No reply', variant: 'warning', rank: 7 },
  closed: { label: 'Closed by company', variant: 'neutral', rank: 8 },
  rejected: { label: 'Rejected', variant: 'danger', rank: 9 },
  withdrawn: { label: 'Withdrawn', variant: 'neutral', rank: 10 },
}

/** Someone decided to end these. */
export const isEnded = (status: OpportunityStatus) =>
  status === 'closed' || status === 'rejected' || status === 'withdrawn'

/** In the active pipeline: not ended, and not given up on for lack of an answer. */
export const isActive = (status: OpportunityStatus) => status !== 'no_reply' && !isEnded(status)

export const TYPE_LABELS: Record<OpportunityType, string> = {
  application: 'Application',
  lead: 'Lead',
}

export const ROUND_CATEGORY_META: Record<
  InterviewRoundCategory,
  { label: string; variant: BadgeVariant }
> = {
  recruiter_screen: { label: 'Recruiter Phone Screen', variant: 'primary' },
  technical_screen: { label: 'Technical Phone Screen', variant: 'primary' },
  coding_dsa: { label: 'Coding & Algorithms', variant: 'interview' },
  system_design: { label: 'System Design', variant: 'interview' },
  take_home_review: { label: 'Take-home Review', variant: 'warning' },
  hiring_manager: { label: 'Hiring Manager', variant: 'interview' },
  behavioral: { label: 'Behavioral & Values', variant: 'neutral' },
  onsite_loop: { label: 'Onsite / Panel Loop', variant: 'offer' },
}

export const ALL_STATUS_OPTIONS: Array<{ value: OpportunityStatus; label: string }> = (
  Object.entries(STAGE_META) as Array<[OpportunityStatus, { label: string }]>
).map(([value, meta]) => ({ value, label: meta.label }))

export const SOURCE_LABELS: Record<OpportunitySource, string> = {
  cold_email: 'Cold email',
  linkedin: 'LinkedIn',
  company_site: 'Company site',
  job_board: 'Job board',
  recruiter: 'Recruiter wrote first',
  referral: 'Referral',
  other: 'Other or unclear',
}

export const SOURCE_OPTIONS = (Object.entries(SOURCE_LABELS) as Array<[OpportunitySource, string]>).map(
  ([value, label]) => ({ value, label })
)

export const OUTCOME_META: Record<MilestoneOutcome, { label: string; variant: BadgeVariant }> = {
  good: { label: 'Went well', variant: 'offer' },
  mixed: { label: 'Mixed', variant: 'warning' },
  poor: { label: 'Went badly', variant: 'danger' },
  did_not_happen: { label: 'Did not happen', variant: 'neutral' },
  submitted: { label: 'Submitted', variant: 'offer' },
}
