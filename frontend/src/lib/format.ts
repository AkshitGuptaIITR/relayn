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

export function buildGmailThreadUrl(threadId: string | null | undefined): string | null {
  if (!threadId || !threadId.trim()) return null
  return `https://mail.google.com/mail/u/0/#all/${encodeURIComponent(threadId.trim())}`
}
