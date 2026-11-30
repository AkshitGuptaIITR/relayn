import type { BadgeVariant } from '../components/ui/badge'
import type { InterviewRoundCategory, OpportunityStatus, OpportunityType } from '../types/career'

export const STAGE_META: Record<
  OpportunityStatus,
  { label: string; variant: BadgeVariant; rank: number }
> = {
  lead: { label: 'Recruiter Lead', variant: 'neutral', rank: 1 },
  applied: { label: 'Applied', variant: 'neutral', rank: 2 },
  screening: { label: 'Screening', variant: 'primary', rank: 3 },
  assessment: { label: 'Assessment / OA', variant: 'primary', rank: 4 },
  interviewing: { label: 'Interviewing', variant: 'interview', rank: 5 },
  offer: { label: 'Offer', variant: 'offer', rank: 6 },
  rejected: { label: 'Rejected', variant: 'danger', rank: 7 },
  withdrawn: { label: 'Withdrawn', variant: 'neutral', rank: 8 },
}

export const TYPE_LABELS: Record<OpportunityType, string> = {
  application: 'Application',
  lead: 'Recruiter Lead',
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
