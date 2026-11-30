import { Suspense, lazy, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { ArrowUpRight, BarChart3, GitFork } from 'lucide-react'
import { useAuth } from '../../app/use-auth'
import { cn } from '../../lib/cn'
import { formatDate, formatNumber, formatPercent } from '../../lib/format'
import type { OpportunityStatus, PipelineAnalytics } from '../../types/career'
import { Badge } from '../../components/ui/badge'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '../../components/ui/card'
import { Skeleton } from '../../components/ui/skeleton'

const PipelineSankeyDiagram = lazy(() =>
  import('./pipeline-sankey-diagram').then((mod) => ({ default: mod.PipelineSankeyDiagram })),
)

interface Props {
  analytics: PipelineAnalytics
}

const STAGE_COLORS: Record<OpportunityStatus, string> = {
  lead: '#6B6A64',
  applied: '#52524E',
  screening: '#2563EB',
  assessment: '#2563EB',
  interviewing: '#0F766E',
  offer: '#15803D',
  rejected: '#B91C1C',
  withdrawn: '#A1A1AA',
}

const FUNNEL_COLORS: Record<string, string> = {
  tracked: 'bg-ink-secondary',
  screening: 'bg-primary',
  technical: 'bg-primary',
  interviewing: 'bg-interview',
  offer: 'bg-offer',
}

export function PipelineAnalyticsDashboard({ analytics }: Props) {
  const { auth } = useAuth()
  const timeZone = auth?.timezone || 'UTC'
  const [chartView, setChartView] = useState<'funnel' | 'sankey'>('funnel')

  const {
    summary,
    funnel_stages,
    status_distribution,
    source_yield,
    stale_opportunities,
    sankey_nodes,
    sankey_links,
  } = analytics

  const chartData = status_distribution.map((item) => ({
    name: item.label,
    count: item.count,
    status: item.status,
    fill: STAGE_COLORS[item.status] ?? '#52524E',
  }))

  return (
    <section aria-labelledby="analytics-heading" className="space-y-6">
      <div className="flex flex-col gap-3 lg:flex-row lg:items-end lg:justify-between">
        <div>
          <h2 id="analytics-heading" className="text-lg font-semibold tracking-tight text-ink">
            Pipeline Conversion & Health
          </h2>
          <p className="text-sm text-ink-muted">
            Measured from recorded application milestones and email events.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant="primary" dot>
              Screen rate: {formatPercent(summary.screen_rate)}
            </Badge>
            <Badge variant="interview" dot>
              Interview rate: {formatPercent(summary.interview_rate)}
            </Badge>
            <Badge variant={summary.offers_count > 0 ? 'offer' : 'neutral'} dot>
              Offer rate: {formatPercent(summary.offer_rate)}
            </Badge>
          </div>

          <div
            role="group"
            aria-label="Pipeline chart view"
            className="inline-flex items-center rounded-lg border border-border bg-rail p-0.5"
          >
            <button
              type="button"
              aria-pressed={chartView === 'funnel'}
              onClick={() => setChartView('funnel')}
              className={cn(
                'inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary',
                chartView === 'funnel'
                  ? 'bg-surface text-ink shadow-xs'
                  : 'text-ink-secondary hover:text-ink',
              )}
            >
              <BarChart3 className="h-3.5 w-3.5" aria-hidden="true" />
              Funnel
            </button>
            <button
              type="button"
              aria-pressed={chartView === 'sankey'}
              onClick={() => setChartView('sankey')}
              className={cn(
                'inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary',
                chartView === 'sankey'
                  ? 'bg-surface text-ink shadow-xs'
                  : 'text-ink-secondary hover:text-ink',
              )}
            >
              <GitFork className="h-3.5 w-3.5" aria-hidden="true" />
              Sankey Flow
            </button>
          </div>
        </div>
      </div>

      {chartView === 'sankey' ? (
        <Card>
          <CardHeader>
            <CardTitle>Opportunity Flow Path (Sankey)</CardTitle>
            <CardDescription>
              Exact 1:1 conservation of tracked opportunities flowing from entry through recorded
              milestones to current outcomes.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <Suspense fallback={<Skeleton className="h-[380px] w-full rounded-lg" />}>
              <PipelineSankeyDiagram
                nodes={sankey_nodes ?? []}
                links={sankey_links ?? []}
                totalOpportunities={summary.total_opportunities}
              />
            </Suspense>
          </CardContent>
        </Card>
      ) : (
        /* Row 1: Cumulative Stage Funnel + Current Stage Distribution */
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <Card className="lg:col-span-6">
          <CardHeader>
            <CardTitle>Cumulative Stage Progression</CardTitle>
            <CardDescription>
              Share of tracked opportunities reaching each hiring milestone (includes completed or
              past loops).
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            {funnel_stages.map((stage, index) => {
              const barWidth =
                summary.total_opportunities > 0
                  ? Math.max(stage.count > 0 ? 4 : 0, Math.round(stage.conversion_from_total * 100))
                  : 0
              const targetHref =
                stage.key === 'tracked'
                  ? '/opportunities'
                  : stage.key === 'technical'
                  ? '/opportunities?status=assessment'
                  : `/opportunities?status=${stage.key}`

              return (
                <div key={stage.key} className="space-y-1.5">
                  <div className="flex items-baseline justify-between gap-2 text-sm">
                    <Link
                      to={targetHref}
                      className="font-medium text-ink hover:text-primary transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary rounded"
                    >
                      {stage.label}
                    </Link>
                    <div className="flex items-baseline gap-2.5 text-xs tabular-nums">
                      <span className="font-semibold text-ink">{formatNumber(stage.count)}</span>
                      <span className="text-ink-muted">
                        {formatPercent(stage.conversion_from_total)} of total
                      </span>
                      {index > 0 && (
                        <span className="text-ink-secondary">
                          ({formatPercent(stage.conversion_from_previous)} step)
                        </span>
                      )}
                    </div>
                  </div>
                  <div
                    className="h-2.5 w-full overflow-hidden rounded-full bg-muted"
                    role="progressbar"
                    aria-label={`${stage.label}: ${stage.count} opportunities`}
                    aria-valuenow={stage.count}
                    aria-valuemin={0}
                    aria-valuemax={Math.max(1, summary.total_opportunities)}
                  >
                    <div
                      className={`h-full rounded-full transition-[width] duration-300 ${
                        FUNNEL_COLORS[stage.key] ?? 'bg-primary'
                      }`}
                      style={{ width: `${barWidth}%` }}
                    />
                  </div>
                </div>
              )
            })}
          </CardContent>
        </Card>

        <Card className="lg:col-span-6">
          <CardHeader>
            <CardTitle>Current Status Distribution</CardTitle>
            <CardDescription>
              Live headcount of opportunities across every pipeline state, including withdrawn.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <div className="h-64 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart
                  data={chartData}
                  layout="vertical"
                  margin={{ top: 4, right: 20, left: 12, bottom: 4 }}
                >
                  <CartesianGrid stroke="#E4E2DC" horizontal={false} strokeDasharray="3 3" />
                  <XAxis
                    type="number"
                    allowDecimals={false}
                    stroke="#6B6A64"
                    tick={{ fill: '#6B6A64', fontSize: 12 }}
                    axisLine={{ stroke: '#E4E2DC' }}
                    tickLine={false}
                  />
                  <YAxis
                    dataKey="name"
                    type="category"
                    width={122}
                    stroke="#52524E"
                    tick={{ fill: '#18181B', fontSize: 12 }}
                    axisLine={false}
                    tickLine={false}
                  />
                  <Tooltip
                    cursor={{ fill: '#F1F0EB' }}
                    contentStyle={{
                      backgroundColor: '#FFFFFF',
                      borderColor: '#E4E2DC',
                      borderRadius: '8px',
                      color: '#18181B',
                      fontSize: '12px',
                      boxShadow: '0 4px 12px rgba(24, 24, 27, 0.08)',
                    }}
                    formatter={(value) => [formatNumber(Number(value ?? 0)), 'Opportunities']}
                  />
                  <Bar dataKey="count" radius={[0, 4, 4, 0]} barSize={18}>
                    {chartData.map((entry) => (
                      <Cell key={entry.status} fill={entry.fill} />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          </CardContent>
        </Card>
      </div>
      )}

      {/* Row 2: Channel Yield Comparison + Stale / Ghosted Watchlist */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <Card className="lg:col-span-6">
          <CardHeader>
            <CardTitle>Channel Yield Comparison</CardTitle>
            <CardDescription>
              Compare direct cold applications against inbound recruiter outreach.
            </CardDescription>
          </CardHeader>
          <CardContent className="p-0">
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-left text-sm">
                <thead className="border-b border-border bg-subtle text-xs font-medium text-ink-secondary">
                  <tr>
                    <th scope="col" className="px-5 py-3">
                      Channel
                    </th>
                    <th scope="col" className="px-4 py-3 text-right">
                      Total
                    </th>
                    <th scope="col" className="px-4 py-3 text-right">
                      Active
                    </th>
                    <th scope="col" className="px-4 py-3 text-right">
                      Screen Rate
                    </th>
                    <th scope="col" className="px-5 py-3 text-right">
                      Offers
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {source_yield.map((row) => (
                    <tr key={row.opportunity_type} className="hover:bg-subtle transition-colors">
                      <td className="px-5 py-3.5 font-medium text-ink">
                        <Link
                          to={`/opportunities?type=${row.opportunity_type}`}
                          className="hover:text-primary transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary rounded"
                        >
                          {row.label}
                        </Link>
                      </td>
                      <td className="px-4 py-3.5 text-right tabular-nums text-ink">
                        {formatNumber(row.total)}
                      </td>
                      <td className="px-4 py-3.5 text-right tabular-nums text-ink-secondary">
                        {formatNumber(row.active)}
                      </td>
                      <td className="px-4 py-3.5 text-right tabular-nums font-medium text-primary">
                        {formatPercent(row.screen_rate)}
                      </td>
                      <td className="px-5 py-3.5 text-right tabular-nums font-semibold text-offer">
                        {formatNumber(row.offers)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </CardContent>
        </Card>

        <Card className="lg:col-span-6">
          <CardHeader>
            <CardTitle>Stale & No-Reply Watchlist</CardTitle>
            <CardDescription>
              Open opportunities with zero email activity for 14+ days.
            </CardDescription>
          </CardHeader>
          <CardContent className="p-0">
            {stale_opportunities.length === 0 ? (
              <div className="px-5 py-8 text-center text-sm text-ink-muted">
                No active applications have gone quiet for 14+ days.
              </div>
            ) : (
              <ul className="divide-y divide-border">
                {stale_opportunities.map((item) => {
                  const isGhosted = item.days_since_activity >= 30
                  return (
                    <li key={item.id}>
                      <Link
                        to={`/opportunities/${item.id}`}
                        className="flex items-center justify-between gap-3 px-5 py-3.5 transition-colors hover:bg-subtle focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-primary"
                      >
                        <div className="min-w-0">
                          <div className="truncate text-sm font-medium text-ink">
                            {item.company_name} — {item.role_title}
                          </div>
                          <div className="mt-0.5 text-xs text-ink-muted tabular-nums">
                            Last activity {formatDate(item.last_activity_at, timeZone)}
                          </div>
                        </div>
                        <div className="flex items-center gap-2 shrink-0">
                          <Badge variant={isGhosted ? 'danger' : 'warning'} dot>
                            {item.days_since_activity}d quiet
                          </Badge>
                          <ArrowUpRight className="h-4 w-4 text-ink-muted" aria-hidden="true" />
                        </div>
                      </Link>
                    </li>
                  )
                })}
              </ul>
            )}
          </CardContent>
        </Card>
      </div>
    </section>
  )
}
