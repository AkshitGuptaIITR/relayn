import { Component, type ErrorInfo, type ReactNode } from 'react'
import { AlertTriangle } from 'lucide-react'
import { Button } from './ui/button'

interface Props {
  children: ReactNode
}

interface State {
  hasError: boolean
  errorMessage: string
}

export class ErrorBoundary extends Component<Props, State> {
  state: State = {
    hasError: false,
    errorMessage: '',
  }

  static getDerivedStateFromError(error: Error): State {
    return {
      hasError: true,
      errorMessage: error.message || 'An unexpected rendering error occurred.',
    }
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error('Relayn UI ErrorBoundary caught error:', error, info)
  }

  private handleReset = () => {
    this.setState({ hasError: false, errorMessage: '' })
  }

  render() {
    if (this.state.hasError) {
      return (
        <div
          role="alert"
          className="mx-auto my-12 max-w-lg rounded-xl border border-danger-border bg-surface p-6 text-ink"
        >
          <div className="flex items-start gap-3">
            <div
              className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-danger-tint text-danger"
              aria-hidden="true"
            >
              <AlertTriangle className="h-5 w-5" />
            </div>
            <div className="min-w-0 flex-1 space-y-2">
              <h1 className="text-base font-semibold text-ink">Something went wrong rendering this view</h1>
              <p className="text-sm text-ink-secondary leading-relaxed">{this.state.errorMessage}</p>
              <div className="flex flex-wrap gap-2 pt-2">
                <Button variant="primary" size="sm" onClick={this.handleReset}>
                  Try again
                </Button>
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => {
                    window.location.assign('/')
                  }}
                >
                  Go to Overview
                </Button>
              </div>
            </div>
          </div>
        </div>
      )
    }

    return this.props.children
  }
}
