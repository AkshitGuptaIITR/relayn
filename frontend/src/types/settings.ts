export interface SettingsData {
  timezone: string
  is_demo_mode: boolean
  is_setup_completed: boolean
  mailbox_email?: string | null
  sync_status: string
  has_google_credentials: boolean
  google_oauth_configured: boolean
  ai_provider: string
  ai_model: string
  ai_framework: string
  has_gemini_api_key: boolean
}

export interface UpdateSettingsRequest {
  timezone?: string
  is_demo_mode?: boolean
}

export interface LifecycleActionResponse {
  message: string
  status: string
}
