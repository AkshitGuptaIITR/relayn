import { useState, type FormEvent } from 'react'
import { Navigate, useNavigate } from 'react-router-dom'
import { ArrowRight, Eye, EyeOff, Lock } from 'lucide-react'
import { useAuth } from '../../app/use-auth'
import { ApiRequestError } from '../../lib/api'
import { Alert } from '../../components/ui/alert'
import { Badge } from '../../components/ui/badge'
import { Button } from '../../components/ui/button'
import { Input } from '../../components/ui/input'

export function LoginPage() {
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [keepSignedIn, setKeepSignedIn] = useState(false)
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [fieldError, setFieldError] = useState<string | null>(null)
  const [formError, setFormError] = useState<string | null>(null)
  const { auth, login } = useAuth()
  const navigate = useNavigate()

  if (auth?.authenticated) {
    return <Navigate to="/" replace />
  }

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault()
    setFieldError(null)
    setFormError(null)

    if (!password) {
      setFieldError('Enter your local password to unlock Relayn.')
      return
    }

    setIsSubmitting(true)

    try {
      await login(password, keepSignedIn)
      navigate('/', { replace: true })
    } catch (err: unknown) {
      if (err instanceof ApiRequestError && err.status === 429) {
        const retryNote = err.retryAfterSeconds
          ? ` Wait ${err.retryAfterSeconds}s before trying again.`
          : ' Please wait before trying again.'
        setFormError(`${err.message}.${retryNote}`)
      } else {
        setFormError(err instanceof Error ? err.message : 'Authentication failed')
      }
    } finally {
      setIsSubmitting(false)
    }
  }

  return (
    <div className="min-h-screen bg-canvas flex flex-col justify-center px-4 py-12 sm:px-6">
      <main className="mx-auto w-full max-w-md space-y-6">
        {/* Horizontal brand lockup — avoids stacked icon-tile boilerplate */}
        <div className="flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <img src="/favicon.svg" alt="" width={28} height={28} className="h-7 w-7 rounded-md shrink-0" />
            <span className="text-base font-semibold tracking-tight text-ink">Relayn</span>
          </div>
          {auth?.is_demo_mode && (
            <Badge variant="warning" dot>
              Demo Mode
            </Badge>
          )}
        </div>

        <div className="rounded-xl border border-border bg-surface p-6 sm:p-8 space-y-6">
          <div className="space-y-1.5">
            <h1 className="text-2xl font-semibold tracking-tight text-ink text-balance">
              Unlock your career workspace
            </h1>
            <p className="text-sm text-ink-secondary leading-relaxed text-pretty">
              Your private pipeline, interview schedule, and recruiter correspondence.
            </p>
          </div>

          <form className="space-y-5" onSubmit={handleSubmit} noValidate>
            <Input
              id="password"
              name="password"
              type={showPassword ? 'text' : 'password'}
              label="Owner Password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(e) => {
                setPassword(e.target.value)
                if (fieldError) setFieldError(null)
              }}
              placeholder="Enter your local password…"
              error={fieldError ?? undefined}
              leftSlot={<Lock className="h-4 w-4" />}
              rightSlot={
                <button
                  type="button"
                  onClick={() => setShowPassword((prev) => !prev)}
                  aria-label={showPassword ? 'Hide password' : 'Show password'}
                  aria-pressed={showPassword}
                  className="inline-flex h-8 w-8 items-center justify-center rounded-md text-ink-muted hover:text-ink hover:bg-muted transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary cursor-pointer"
                >
                  {showPassword ? (
                    <EyeOff className="h-4 w-4" aria-hidden="true" />
                  ) : (
                    <Eye className="h-4 w-4" aria-hidden="true" />
                  )}
                </button>
              }
            />

            <label
              htmlFor="keep-signed-in"
              className="flex min-h-11 items-center gap-2.5 text-sm text-ink-secondary cursor-pointer select-none"
            >
              <input
                id="keep-signed-in"
                name="keep_signed_in"
                type="checkbox"
                checked={keepSignedIn}
                onChange={(e) => setKeepSignedIn(e.target.checked)}
                className="h-4 w-4 rounded border-border-strong text-primary accent-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2 cursor-pointer"
              />
              <span>Keep me signed in for 30 days on this device</span>
            </label>

            {formError && <Alert variant="danger">{formError}</Alert>}

            <Button
              type="submit"
              size="lg"
              isLoading={isSubmitting}
              loadingText="Unlocking…"
              rightIcon={<ArrowRight className="h-4 w-4" />}
              className="w-full"
            >
              Unlock Relayn
            </Button>
          </form>

          <div className="border-t border-border pt-4">
            <p className="text-xs text-ink-muted leading-relaxed text-pretty">
              Single-owner local installation. Sessions and credentials remain on your&nbsp;machine.
            </p>
          </div>
        </div>
      </main>
    </div>
  )
}
