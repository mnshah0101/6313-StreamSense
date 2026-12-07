import { useEffect, useState } from 'react'
import { api, errorMessage } from '../api'
import { ZONES, zoneLabel, type RegionStats, type RegionSummary, type Zone } from '../data/types'
import { Eyebrow, Segmented, cardCls } from './ui'

const CAVEAT = 'From the heat map (the model\'s signal), not validated against labeled defect locations.'
const pct = (x: number) => `${Math.round(x * 100)}%`

/**
 * 3 x 3 zones over a 16:9 frame; cell alpha = value / max (red, like the heat-map overlay).
 * `format` labels each cell; `selected` outlines one zone.
 */
export function ZoneGrid({ values, format, selected, size = 'sm', label }: {
  values: number[][]
  format?: (v: number) => string
  selected?: Zone | null
  size?: 'sm' | 'lg'
  label: string
}) {
  const flat = values.flat()
  const max = Math.max(...flat, 0)
  return (
    <div role="img" aria-label={label} className={`grid aspect-video grid-cols-3 grid-rows-3 gap-px overflow-hidden rounded-md border border-border-subtle bg-border-subtle ${size === 'sm' ? 'w-40' : 'w-full max-w-md'}`}>
      {ZONES.map((z, i) => {
        const v = flat[i] ?? 0
        const a = max > 0 ? v / max : 0
        return (
          <div
            key={z}
            title={`${zoneLabel(z)}: ${format ? format(v) : v}`}
            className={`flex items-center justify-center bg-bg-primary text-[10px] tabular-nums ${selected === z ? 'outline outline-1 -outline-offset-1 outline-text-primary' : ''}`}
            style={{ backgroundColor: a > 0 ? `rgba(227, 24, 55, ${(0.12 + 0.68 * a).toFixed(3)})` : undefined }}
          >
            {format && v > 0 && <span className={a > 0.5 ? 'text-text-primary' : 'text-text-secondary'}>{format(v)}</span>}
          </div>
        )
      })}
    </div>
  )
}

const EXTENT_HINT = {
  localized: 'a small part of the frame (at most 15%) carries the signal',
  partial: 'between 15% and 40% of the frame carries the signal',
  widespread: 'more than 40% of the frame carries the signal',
} as const

/** One frame: where its heat map puts the defect, in words and a 3 x 3 grid. */
export function FrameRegion({ r }: { r: RegionStats }) {
  return (
    <div className="flex items-start gap-4" title={CAVEAT}>
      <ZoneGrid values={r.zoneShares} format={pct} selected={r.zone} label={r.zone ? `Heat-map signal by zone; strongest ${r.zoneLabel}` : 'Heat-map signal by zone; spread across the frame'} />
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs">
        <dt className="text-text-muted">Zone</dt>
        <dd title={r.zone ? undefined : 'No zone holds 20% of the signal: it is spread across the frame'}>
          {r.zone ? zoneLabel(r.zone) : 'Spread across the frame'} <span className="text-text-muted">· {r.zone ? `${pct(r.zoneShare)} of signal` : `largest zone ${pct(r.zoneShare)}`}</span>
        </dd>
        <dt className="text-text-muted">Extent</dt>
        <dd title={EXTENT_HINT[r.extent]}>{r.extent} <span className="text-text-muted">· {pct(r.coverage)} of frame hot</span></dd>
        <dt className="text-text-muted">Centre</dt>
        <dd className="tabular-nums" title="Signal-weighted centre; 0,0 is the top-left corner">x {r.centroid.x.toFixed(2)}, y {r.centroid.y.toFixed(2)}</dd>
      </dl>
    </div>
  )
}

/**
 * Per match: where the defects are, counted over every heat map (dominant zone per frame),
 * overall or for one defect type. Refetches when `version` changes (a job finished or advanced).
 */
export function MatchRegions({ gameId, version }: { gameId: string; version: string }) {
  const [data, setData] = useState<RegionSummary | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [defect, setDefect] = useState('all')
  const [view, setView] = useState<'counts' | 'shares'>('counts')
  useEffect(() => {
    let cancelled = false
    api.gameRegions(gameId)
      .then((d) => { if (!cancelled) { setData(d); setErr(null) } })
      .catch((e) => { if (!cancelled) setErr(errorMessage(e)) })
    return () => { cancelled = true }
  }, [gameId, version])

  if (err) return <section className={cardCls}><h2 className="text-sm font-medium">Defect locations</h2><div className="mt-2 text-xs text-red-400">{err}</div></section>
  if (!data || data.flaggedFrames === 0) return null

  const defects = Object.keys(data.byDefect)
  const d = defect !== 'all' && data.byDefect[defect] ? data.byDefect[defect] : data
  const st = data.heatmapStatus
  const without = data.flaggedFrames - (st.available ?? 0)
  // Busiest zone(s), in words.
  const counts = d.zoneCounts.flat()
  const top = ZONES.map((z, i) => ({ z, n: counts[i] })).filter((x) => x.n > 0).sort((a, b) => b.n - a.n).slice(0, 3)

  return (
    <section className={cardCls}>
      <div className="mb-3 flex flex-wrap items-center gap-3">
        <h2 className="text-sm font-medium" title={CAVEAT}>Defect locations</h2>
        <span className="text-[11px] text-text-muted" title={`Without a heat map: ${st.unsupported ?? 0} global defects (lighting, weather: no region), ${st.not_requested ?? 0} not localized (long matches localize alerted frames), ${st.failed ?? 0} failed. A frame without a heat map is not a clean frame.`}>
          {data.frames} of {data.flaggedFrames} flagged frames have a heat map{without > 0 ? ` · ${without} without` : ''}
        </span>
        <div className="ml-auto flex flex-wrap items-center gap-2">
          {defects.length > 1 && (
            <Segmented value={defect} onChange={setDefect} options={[{ value: 'all', label: 'All' }, ...defects.map((x) => ({ value: x, label: `${x} (${data.byDefect[x].frames})` }))]} />
          )}
          <Segmented value={view} onChange={setView} options={[{ value: 'counts', label: 'Frames' }, { value: 'shares', label: 'Signal' }]} />
        </div>
      </div>
      {d.frames === 0 ? (
        <div className="py-6 text-center text-sm text-text-muted">No heat maps yet{data.flaggedFrames ? ': flagged frames here are global defects or not localized.' : '.'}</div>
      ) : (
        <div className="flex flex-col gap-6 md:flex-row md:items-start">
          <div className="md:w-1/2">
            <ZoneGrid
              size="lg"
              values={view === 'counts' ? d.zoneCounts : d.meanShares}
              format={view === 'counts' ? (v) => String(v) : pct}
              label={view === 'counts' ? 'Frames per dominant zone' : 'Mean share of the heat-map signal per zone'}
            />
            <div className="mt-1.5 text-[11px] text-text-muted">
              {view === 'counts' ? 'Frames whose strongest heat-map zone is each ninth of the frame.' : 'Average share of each frame\'s heat-map signal per zone.'}
              {view === 'counts' && d.noZone > 0 && ` ${d.noZone} spread across the frame (no single zone) are not placed.`}
            </div>
          </div>
          <div className="flex flex-1 flex-col gap-4 text-xs">
            <div>
              <Eyebrow>Most affected</Eyebrow>
              <ol className="mt-1.5 flex flex-col gap-1">
                {top.length === 0 && <li className="text-text-muted">No single zone stands out: the signal is spread across the frame.</li>}
                {top.map((x) => (
                  <li key={x.z} className="flex items-center gap-2">
                    <span className="w-28">{zoneLabel(x.z)}</span>
                    <span className="h-1.5 flex-1 rounded-sm bg-border-subtle"><span className="block h-1.5 rounded-sm bg-accent" style={{ width: pct(x.n / d.frames) }} /></span>
                    <span className="w-16 text-right tabular-nums text-text-secondary">{x.n} · {pct(x.n / d.frames)}</span>
                  </li>
                ))}
              </ol>
            </div>
            <div>
              <Eyebrow>Extent</Eyebrow>
              <div className="mt-1.5 flex gap-4">
                {(['localized', 'partial', 'widespread'] as const).map((k) => (
                  <div key={k} title={EXTENT_HINT[k]}>
                    <div className="font-display text-xl font-bold tabular-nums">{d.extents[k]}</div>
                    <div className="text-[11px] text-text-muted">{k}</div>
                  </div>
                ))}
              </div>
            </div>
            {data.methods.length > 0 && <div className="text-[11px] text-text-muted" title={CAVEAT}>Method: {data.methods.map((m) => m.replace(/_/g, ' ')).join(', ')} · not validated</div>}
          </div>
        </div>
      )}
    </section>
  )
}
