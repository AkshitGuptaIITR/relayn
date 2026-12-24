const DATE_ONLY_PATTERN = /^\d{4}-\d{2}-\d{2}$/

function parseDateInput(value: string): { date: Date; isDateOnly: boolean } | null {
  if (!value) return null
  if (DATE_ONLY_PATTERN.test(value)) {
    const [year, month, day] = value.split('-').map(Number)
    // Anchor calendar dates at UTC noon so timezone conversions never shift the calendar day
    return { date: new Date(Date.UTC(year, month - 1, day, 12, 0, 0)), isDateOnly: true }
  }
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return null
  return { date: parsed, isDateOnly: false }
}

export function formatDate(
  value: string | null | undefined,
  timeZone = 'UTC',
  options?: Intl.DateTimeFormatOptions
): string {
  if (!value) return '—'
  const parsed = parseDateInput(value)
  if (!parsed) return value

  try {
    return new Intl.DateTimeFormat(undefined, {
      month: 'short',
      day: 'numeric',
      year: 'numeric',
      timeZone: parsed.isDateOnly ? 'UTC' : timeZone,
      ...options,
    }).format(parsed.date)
  } catch {
    return new Intl.DateTimeFormat(undefined, {
      month: 'short',
      day: 'numeric',
      year: 'numeric',
      ...options,
    }).format(parsed.date)
  }
}

export function formatDateTime(
  value: string | null | undefined,
  timeZone = 'UTC'
): string {
  if (!value) return '—'
  const parsed = parseDateInput(value)
  if (!parsed) return value

  try {
    return new Intl.DateTimeFormat(undefined, {
      month: 'short',
      day: 'numeric',
      hour: 'numeric',
      minute: '2-digit',
      timeZone,
    }).format(parsed.date)
  } catch {
    return new Intl.DateTimeFormat(undefined, {
      month: 'short',
      day: 'numeric',
      hour: 'numeric',
      minute: '2-digit',
    }).format(parsed.date)
  }
}

export function formatNumber(value: number): string {
  return new Intl.NumberFormat().format(value)
}

export function formatPercent(ratio: number, maximumFractionDigits = 0): string {
  return new Intl.NumberFormat(undefined, {
    style: 'percent',
    maximumFractionDigits,
  }).format(ratio)
}

/** Allow only http(s) URLs to prevent javascript:/data: injection from extracted text. */
export function sanitizeExternalUrl(url: string | null | undefined): string | null {
  if (!url) return null
  const trimmed = url.trim()
  try {
    const parsed = new URL(trimmed)
    if (parsed.protocol === 'https:' || parsed.protocol === 'http:') {
      return parsed.toString()
    }
    return null
  } catch {
    return null
  }
}

/** Link to a thread in the connected account, which matters when several Google accounts are signed in. */
export function buildGmailThreadUrl(
  threadId: string | null | undefined,
  account?: string | null
): string | null {
  if (!threadId || !threadId.trim()) return null
  const selector = account ? `?authuser=${encodeURIComponent(account)}` : 'u/0/'
  return `https://mail.google.com/mail/${selector}#all/${encodeURIComponent(threadId.trim())}`
}

export function formatTime(value: string | null | undefined, timeZone = 'UTC'): string {
  return formatDate(value, timeZone, {
    year: undefined,
    month: undefined,
    day: undefined,
    hour: 'numeric',
    minute: '2-digit',
  })
}

/** Calendar date such as 2026-12-24 in a timezone. */
export function dayInZone(date: Date, timeZone: string): string {
  try {
    return new Intl.DateTimeFormat('en-CA', { timeZone }).format(date)
  } catch {
    return new Intl.DateTimeFormat('en-CA').format(date)
  }
}

export function shiftDay(day: string, count: number): string {
  const date = new Date(`${day}T12:00:00Z`)
  date.setUTCDate(date.getUTCDate() + count)
  return date.toISOString().slice(0, 10)
}

/** "Today", "Tomorrow", "Yesterday" or a short date. */
export function relativeDay(day: string, today: string): string {
  if (day === today) return 'Today'
  if (day === shiftDay(today, 1)) return 'Tomorrow'
  if (day === shiftDay(today, -1)) return 'Yesterday'
  return formatDate(day, 'UTC', { weekday: 'short', year: undefined })
}
