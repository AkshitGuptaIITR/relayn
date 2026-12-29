export interface SettingsData {
  timezone: string
  is_demo_mode: boolean
  is_setup_completed: boolean
  mailbox_email?: string | null
  sync_status: string
  has_google_credentials: boolean
  google_oauth_configured: boolean
  mail_reader: 'relayn' | 'claude'
  ai_provider: string
  ai_model: string
  ai_framework: string
  has_gemini_api_key: boolean
  has_calendar_access: boolean
  calendar_synced_at?: string | null
  calendar_error?: string | null
  owner_name?: string | null
  weekly_outreach_goal?: number | null
  weekly_application_goal?: number | null
}

export interface UpdateSettingsRequest {
  timezone?: string
  is_demo_mode?: boolean
  owner_name?: string | null
  weekly_outreach_goal?: number | null
  weekly_application_goal?: number | null
}

export interface LifecycleActionResponse {
  message: string
  status: string
}
