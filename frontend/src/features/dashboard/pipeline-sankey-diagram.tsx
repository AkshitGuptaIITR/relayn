import { useMemo, useState, type KeyboardEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  sankey as d3Sankey,
  sankeyJustify,
  sankeyLinkHorizontal,
  type SankeyLink,
  type SankeyNode,
} from 'd3-sankey'
import { ArrowRight, GitFork } from 'lucide-react'
import { formatNumber, formatPercent } from '../../lib/format'
import type { SankeyLinkData, SankeyNodeData } from '../../types/career'
import { EmptyState } from '../../components/ui/empty-state'

interface PipelineSankeyDiagramProps {
  nodes: SankeyNodeData[]
  links: SankeyLinkData[]
  totalOpportunities: number
}

type LayoutNode = SankeyNode<SankeyNodeData, SankeyLinkData>
type LayoutLink = SankeyLink<SankeyNodeData, SankeyLinkData>

const TONE_HEX: Record<string, string> = {
  neutral: '#52524E',
  primary: '#2563EB',
  interview: '#0F766E',
  offer: '#15803D',
  warning: '#B45309',
  danger: '#B91C1C',
  muted: '#6B6A64',
}

function getToneColor(tone: string): string {
  return TONE_HEX[tone] ?? '#52524E'
}

function getLayoutNode(endpoint: string | number | LayoutNode): LayoutNode | null {
  return typeof endpoint === 'object' && endpoint !== null ? endpoint : null
}

export function PipelineSankeyDiagram({
  nodes,
  links,
  totalOpportunities,
}: PipelineSankeyDiagramProps) {
  const navigate = useNavigate()
  const [activeNodeId, setActiveNodeId] = useState<string | null>(null)
  const [activeLinkKey, setActiveLinkKey] = useState<string | null>(null)

  const layout = useMemo(() => {
    const validLinks = links.filter((link) => link.value > 0)
    const validNodes = nodes.filter((node) => node.count > 0)

    if (validNodes.length === 0 || validLinks.length === 0) {
      return null
    }

    const generator = d3Sankey<SankeyNodeData, SankeyLinkData>()
      .nodeId((d) => d.id)
      .nodeAlign(sankeyJustify)
      .nodeWidth(14)
      .nodePadding(24)
      .extent([
        [176, 26],
        [744, 354],
      ])

    const graph = generator({
      nodes: validNodes.map((n) => ({ ...n })),
      links: validLinks.map((l) => ({ ...l })),
    })

    return {
      nodes: graph.nodes,
      links: graph.links,
    }
  }, [nodes, links])

  if (!layout) {
    return (
      <EmptyState
        icon={<GitFork className="h-5 w-5" />}
        title="No pipeline paths to trace yet"
        description="Once you track applications and hiring milestones, each opportunity's path flows from entry to outcome here."
      />
    )
  }

  const linkPathGenerator = sankeyLinkHorizontal<SankeyNodeData, SankeyLinkData>()

  const isLinkHighlighted = (link: LayoutLink): boolean => {
    const src = getLayoutNode(link.source)
    const tgt = getLayoutNode(link.target)
    if (!src || !tgt) return false
    const key = `${src.id}->${tgt.id}`
    if (activeLinkKey) {
      return key === activeLinkKey
    }
    if (activeNodeId) {
      return src.id === activeNodeId || tgt.id === activeNodeId
    }
    return false
  }

  const hasSelection = activeNodeId !== null || activeLinkKey !== null

  const activeNode = activeNodeId
    ? layout.nodes.find((node) => node.id === activeNodeId) ?? null
    : null

  const activeLink = activeLinkKey
    ? layout.links.find((link) => {
        const src = getLayoutNode(link.source)
        const tgt = getLayoutNode(link.target)
        return src && tgt && `${src.id}->${tgt.id}` === activeLinkKey
      }) ?? null
    : null

  const handleNodeKeyDown = (event: KeyboardEvent<SVGGElement>, href?: string | null) => {
    if (!href) return
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      navigate(href)
    }
  }

  const activeLinkSource = activeLink ? getLayoutNode(activeLink.source) : null
  const activeLinkTarget = activeLink ? getLayoutNode(activeLink.target) : null

  return (
    <div className="space-y-4">
      {/* Live focus/hover inspector strip — avoids overlapping SVG tooltips */}
      <div className="flex min-h-9 flex-wrap items-center justify-between gap-2 rounded-lg border border-border bg-subtle px-3.5 py-2 text-xs text-ink-secondary">
        {activeLink && activeLinkSource && activeLinkTarget ? (
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-medium text-ink">{activeLinkSource.label}</span>
            <ArrowRight className="h-3.5 w-3.5 text-ink-muted" aria-hidden="true" />
            <span className="font-medium text-ink">{activeLinkTarget.label}</span>
            <span className="tabular-nums font-semibold text-ink">
              {formatNumber(activeLink.value)}{' '}
              {activeLink.value === 1 ? 'opportunity' : 'opportunities'}
            </span>
            <span className="tabular-nums text-ink-muted">
              (
              {formatPercent(
                totalOpportunities > 0 ? (activeLink.value / totalOpportunities) * 100 : 0,
              )}{' '}
              of tracked)
            </span>
          </div>
        ) : activeNode ? (
          <div className="flex flex-wrap items-center gap-2">
            <span
              className="inline-block h-2.5 w-2.5 rounded-full"
              style={{ backgroundColor: getToneColor(activeNode.tone) }}
              aria-hidden="true"
            />
            <span className="font-medium text-ink">{activeNode.label}</span>
            <span className="tabular-nums font-semibold text-ink">
              {formatNumber(activeNode.count)}{' '}
              {activeNode.count === 1 ? 'opportunity' : 'opportunities'}
            </span>
            {activeNode.filter_href ? (
              <span className="text-primary">Click node to open filtered list</span>
            ) : null}
          </div>
        ) : (
          <span>
            Each ribbon represents real recorded opportunities conserving exact flow from entry to
            outcome. Select any node with a filter to inspect those opportunities.
          </span>
        )}
      </div>

      <div className="overflow-hidden rounded-lg border border-border bg-surface p-2 sm:p-3">
        <svg
          viewBox="0 0 920 380"
          className="h-auto w-full max-w-full select-none"
          role="img"
          aria-labelledby="pipeline-sankey-title pipeline-sankey-desc"
          onMouseLeave={() => {
            setActiveNodeId(null)
            setActiveLinkKey(null)
          }}
        >
          <title id="pipeline-sankey-title">Pipeline Opportunity Flow Sankey Diagram</title>
          <desc id="pipeline-sankey-desc">
            Flow diagram tracing {formatNumber(totalOpportunities)} opportunities from initial entry
            through recorded hiring milestones to current outcomes.
          </desc>

          {/* Ribbons / Links */}
          <g fill="none">
            {layout.links.map((link) => {
              const src = getLayoutNode(link.source)
              const tgt = getLayoutNode(link.target)
              if (!src || !tgt) return null

              const key = `${src.id}->${tgt.id}`
              const d = linkPathGenerator(link) ?? undefined
              if (!d) return null

              const highlighted = isLinkHighlighted(link)
              const strokeOpacity = hasSelection ? (highlighted ? 0.56 : 0.12) : 0.3

              return (
                <path
                  key={key}
                  d={d}
                  stroke={getToneColor(tgt.tone)}
                  strokeWidth={Math.max(2, link.width ?? 2)}
                  strokeOpacity={strokeOpacity}
                  className="cursor-pointer transition-opacity duration-150"
                  onMouseEnter={() => {
                    setActiveLinkKey(key)
                    setActiveNodeId(null)
                  }}
                  onMouseLeave={() => setActiveLinkKey(null)}
                />
              )
            })}
          </g>

          {/* Nodes & Labels */}
          <g>
            {layout.nodes.map((node) => {
              const x0 = node.x0 ?? 0
              const x1 = node.x1 ?? 0
              const y0 = node.y0 ?? 0
              const y1 = node.y1 ?? 0
              const nodeHeight = Math.max(8, y1 - y0)
              const yMid = (y0 + y1) / 2
              const xMid = (x0 + x1) / 2
              const color = getToneColor(node.tone)
              const isSelected = activeNodeId === node.id
              const clickable = Boolean(node.filter_href)

              const countText = `${formatNumber(node.count)}`
              const fullText = `${node.label} (${countText})`

              const isEntry = node.column === 0
              const isOutcome = node.column === 4

              const pillWidth = Math.max(96, fullText.length * 6.8 + 18)

              return (
                <g
                  key={node.id}
                  role={clickable ? 'button' : undefined}
                  tabIndex={clickable ? 0 : undefined}
                  aria-label={
                    clickable
                      ? `${node.label}: ${formatNumber(node.count)} opportunities. Open filtered list.`
                      : `${node.label}: ${formatNumber(node.count)} opportunities.`
                  }
                  className={
                    clickable
                      ? 'cursor-pointer outline-none focus-visible:opacity-100'
                      : 'outline-none'
                  }
                  onMouseEnter={() => {
                    setActiveNodeId(node.id)
                    setActiveLinkKey(null)
                  }}
                  onMouseLeave={() => setActiveNodeId(null)}
                  onFocus={() => {
                    setActiveNodeId(node.id)
                    setActiveLinkKey(null)
                  }}
                  onBlur={() => setActiveNodeId(null)}
                  onClick={() => {
                    if (node.filter_href) {
                      navigate(node.filter_href)
                    }
                  }}
                  onKeyDown={(e) => handleNodeKeyDown(e, node.filter_href)}
                >
                  {isSelected ? (
                    <rect
                      x={x0 - 3}
                      y={y0 - 3}
                      width={Math.max(14, x1 - x0) + 6}
                      height={nodeHeight + 6}
                      rx={5}
                      fill="none"
                      stroke="#2563EB"
                      strokeWidth={2}
                    />
                  ) : null}

                  <rect
                    x={x0}
                    y={y0}
                    width={Math.max(12, x1 - x0)}
                    height={nodeHeight}
                    rx={3}
                    fill={color}
                    fillOpacity={hasSelection && !isSelected ? 0.68 : 0.96}
                    stroke="#FFFFFF"
                    strokeWidth={1}
                  />

                  {isEntry ? (
                    <g pointerEvents="none">
                      <text
                        x={x0 - 12}
                        y={yMid - 4}
                        textAnchor="end"
                        fontSize={12}
                        fontWeight={600}
                        fill="#18181B"
                      >
                        {node.label}
                      </text>
                      <text
                        x={x0 - 12}
                        y={yMid + 12}
                        textAnchor="end"
                        fontSize={12}
                        fontWeight={500}
                        fill="#6B6A64"
                        style={{ fontVariantNumeric: 'tabular-nums' }}
                      >
                        {countText} {node.count === 1 ? 'opportunity' : 'opportunities'}
                      </text>
                    </g>
                  ) : isOutcome ? (
                    <g pointerEvents="none">
                      <text
                        x={x1 + 12}
                        y={yMid - 4}
                        textAnchor="start"
                        fontSize={12}
                        fontWeight={600}
                        fill="#18181B"
                      >
                        {node.label}
                      </text>
                      <text
                        x={x1 + 12}
                        y={yMid + 12}
                        textAnchor="start"
                        fontSize={12}
                        fontWeight={500}
                        fill="#6B6A64"
                        style={{ fontVariantNumeric: 'tabular-nums' }}
                      >
                        {countText} {node.count === 1 ? 'opportunity' : 'opportunities'}
                      </text>
                    </g>
                  ) : (
                    <g pointerEvents="none">
                      <rect
                        x={xMid - pillWidth / 2}
                        y={yMid - 12}
                        width={pillWidth}
                        height={24}
                        rx={6}
                        fill="#FFFFFF"
                        fillOpacity={0.94}
                        stroke={isSelected ? '#2563EB' : '#E4E2DC'}
                        strokeWidth={1}
                      />
                      <text
                        x={xMid}
                        y={yMid + 4}
                        textAnchor="middle"
                        fontSize={12}
                        fontWeight={600}
                        fill="#18181B"
                        style={{ fontVariantNumeric: 'tabular-nums' }}
                      >
                        {fullText}
                      </text>
                    </g>
                  )}
                </g>
              )
            })}
          </g>
        </svg>
      </div>

      {/* Accessible tabular breakdown for keyboard / screen-reader precision */}
      <details className="rounded-lg border border-border bg-subtle px-4 py-3 text-sm">
        <summary className="cursor-pointer font-medium text-ink outline-none focus-visible:text-primary">
          View exact pipeline flow table
        </summary>
        <div className="mt-3 overflow-x-auto">
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-border text-ink-muted">
                <th className="py-2 pr-4 font-medium">From</th>
                <th className="py-2 pr-4 font-medium">To</th>
                <th className="py-2 pr-4 text-right font-medium">Opportunities</th>
                <th className="py-2 text-right font-medium">Share of total</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border text-ink">
              {layout.links.map((link) => {
                const src = getLayoutNode(link.source)
                const tgt = getLayoutNode(link.target)
                if (!src || !tgt) return null
                const pct = totalOpportunities > 0 ? (link.value / totalOpportunities) * 100 : 0
                return (
                  <tr key={`row-${src.id}-${tgt.id}`}>
                    <td className="py-2 pr-4 font-medium">{src.label}</td>
                    <td className="py-2 pr-4">{tgt.label}</td>
                    <td className="py-2 pr-4 text-right tabular-nums">
                      {formatNumber(link.value)}
                    </td>
                    <td className="py-2 text-right tabular-nums text-ink-muted">
                      {formatPercent(pct)}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </details>
    </div>
  )
}
