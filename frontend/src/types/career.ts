import type { ChannelStats, MilestoneOutcome, OpportunitySource } from './planner'

export type OpportunityType = 'application' | 'lead'

export type OpportunityStatus =
  | 'lead'
  | 'applied'
  | 'screening'
  | 'interviewing'
  | 'assessment'
  | 'offer'
  | 'no_reply'
  | 'closed'
  | 'rejected'
  | 'withdrawn'

export type InterviewRoundCategory =
  | 'recruiter_screen'
  | 'technical_screen'
  | 'coding_dsa'
  | 'system_design'
  | 'take_home_review'
  | 'hiring_manager'
  | 'behavioral'
  | 'onsite_loop'

export interface Contact {
  id: string
  name: string
  email: string
  role?: string | null
  linkedin_url?: string | null
  is_excluded?: boolean
}

export interface ContactOpportunityRef {
  id: string
  company_name: string
  role_title: string
  opportunity_type: OpportunityType
  status: OpportunityStatus
}

export interface ContactDirectoryItem {
  id: string
  name: string
  email: string
  role?: string | null
  linkedin_url?: string | null
  company_name?: string | null
  company_domain?: string | null
  last_interaction_at?: string | null
  opportunities: ContactOpportunityRef[]
}

export interface Milestone {
  id: string
  title: string
  milestone_type: 'interview' | 'technical_assessment' | 'deadline' | 'offer_response'
  round_category?: InterviewRoundCategory | null
  round_number?: number | null
  meeting_url?: string | null
  prep_notes?: string | null
  scheduled_at?: string | null
  scheduled_date?: string | null
  is_time_uncertain: boolean
  status: string
  outcome?: MilestoneOutcome | null
  outcome_notes?: string | null
  is_from_calendar: boolean
}

export interface FollowUpTask {
  id: string
  title: string
  description?: string | null
  due_date: string
  status: 'pending' | 'completed' | 'dismissed'
}

export interface OpportunityEvent {
  id: string
  event_type: string
  summary: string
  occurred_at: string
  email_message_id?: string | null
  gmail_thread_id?: string | null
  provenance?: string
}

export interface SourceEmail {
  id: string
  gmail_message_id: string
  gmail_thread_id: string
  direction: string
  sender: string
  subject: string
  snippet: string
  classification_evidence?: string | null
  sent_at: string
}

export interface OpportunitySummary {
  id: string
  company_name: string
  company_domain?: string | null
  role_title: string
  opportunity_type: OpportunityType
  status: OpportunityStatus
  salary_text?: string | null
  location?: string | null
  source?: OpportunitySource | null
  last_activity_at: string
  pending_follow_ups_count: number
  upcoming_interviews_count: number
}

export interface OpportunityDetail {
  id: string
  company_name: string
  company_domain?: string | null
  role_title: string
  opportunity_type: OpportunityType
  status: OpportunityStatus
  provenance: string
  record_version: number
  salary_text?: string | null
  location?: string | null
  notes?: string | null
  source?: OpportunitySource | null
  nudges_muted: boolean
  snoozed_until?: string | null
  created_at: string
  updated_at: string
  contacts: Contact[]
  milestones: Milestone[]
  follow_ups: FollowUpTask[]
  events: OpportunityEvent[]
  source_emails: SourceEmail[]
}

export interface UpdateOpportunityPayload {
  status?: OpportunityStatus
  role_title?: string
  opportunity_type?: OpportunityType
  location?: string
  salary_text?: string
  notes?: string
  source?: OpportunitySource
  expected_version?: number
}

export interface ProposedChanges {
  company_name?: string | null
  role_title?: string | null
  stage?: OpportunityStatus | string | null
  confidence?: number | null
  reason?: string | null
  [key: string]: string | number | boolean | null | undefined
}

export interface FollowUpDirectoryItem {
  id: string
  opportunity_id: string
  company_name: string
  role_title: string
  opportunity_status: OpportunityStatus
  title: string
  description?: string | null
  due_date: string
  is_overdue: boolean
  status: 'pending' | 'completed' | 'dismissed'
  created_at: string
}

export interface ReviewProposal {
  id: string
  email_message_id: string
  opportunity_id?: string | null
  proposal_type: string
  proposed_changes: ProposedChanges
  status: 'pending' | 'accepted' | 'edited' | 'dismissed'
  created_at: string
  resolved_at?: string | null
  email_subject?: string | null
  email_sender?: string | null
  email_snippet?: string | null
  email_evidence?: string | null
  email_sent_at?: string | null
  gmail_thread_id?: string | null
  current_company_name?: string | null
  current_role_title?: string | null
  current_status?: OpportunityStatus | null
}

export interface ResolveReviewProposalPayload {
  company_name?: string
  role_title?: string
  stage?: OpportunityStatus
}

export interface FunnelStage {
  key: string
  label: string
  count: number
  conversion_from_total: number
  conversion_from_previous: number
}

export interface StatusCount {
  status: OpportunityStatus
  label: string
  count: number
}

export interface SourceYield {
  opportunity_type: OpportunityType
  label: string
  total: number
  active: number
  reached_screen: number
  reached_interview: number
  offers: number
  screen_rate: number
  offer_rate: number
}

export interface StaleOpportunity {
  id: string
  company_name: string
  role_title: string
  status: OpportunityStatus
  days_since_activity: number
  last_activity_at: string
}

export interface BriefingMilestone {
  id: string
  opportunity_id: string
  company_name: string
  role_title: string
  title: string
  milestone_type: Milestone['milestone_type']
  round_category?: InterviewRoundCategory | null
  scheduled_at?: string | null
  scheduled_date?: string | null
  is_time_uncertain: boolean
  meeting_url?: string | null
}

export interface BriefingFollowUp {
  id: string
  opportunity_id: string
  company_name: string
  role_title: string
  title: string
  due_date: string
  is_overdue: boolean
}

export interface BriefingActivity {
  id: string
  opportunity_id: string
  company_name: string
  role_title: string
  event_type: string
  summary: string
  occurred_at: string
}

export interface AnalyticsSummary {
  total_opportunities: number
  active_pipeline: number
  applications_count: number
  leads_count: number
  active_interviews_count: number
  upcoming_interviews_count: number
  offers_count: number
  rejected_count: number
  withdrawn_count: number
  no_reply_count: number
  closed_count: number
  pending_follow_ups_count: number
  overdue_follow_ups_count: number
  pending_reviews_count: number
  screen_rate: number
  interview_rate: number
  offer_rate: number
}

export interface SankeyNodeData {
  id: string
  label: string
  column: number
  count: number
  tone: 'neutral' | 'primary' | 'interview' | 'offer' | 'warning' | 'danger' | 'muted' | string
  filter_href?: string | null
}

export interface SankeyLinkData {
  source: string
  target: string
  value: number
}

export interface PipelineAnalytics {
  summary: AnalyticsSummary
  funnel_stages: FunnelStage[]
  status_distribution: StatusCount[]
  source_yield: SourceYield[]
  stale_opportunities: StaleOpportunity[]
  upcoming_milestones: BriefingMilestone[]
  priority_follow_ups: BriefingFollowUp[]
  recent_activity: BriefingActivity[]
  sankey_nodes: SankeyNodeData[]
  sankey_links: SankeyLinkData[]
  channels: ChannelStats[]
}
