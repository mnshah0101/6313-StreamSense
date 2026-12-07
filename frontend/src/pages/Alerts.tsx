import { useMemo, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { useStore } from '../store'
import { useAuth } from '../auth'
import { gameTitle } from '../data/format'
import { DEFECT_TYPES, ZONES, worstSev, zoneLabel, type Alert } from '../data/types'
import AlertTable from '../components/AlertTable'
import { EmptyState, IconSearch, Segmented, btnGhost, btnGhostRow, inputCls } from '../components/ui'

type Status = 'open' | 'reviewed' | 'all'
type Sort = 'severity' | 'newest' | 'oldest' | 'reviewed'
const SINCE: Record<string, number> = { '24h': 864e5, '7d': 7 * 864e5, '30d': 30 * 864e5 }
const PAGE = 100

/**
 * Every alert across matches, with filters (status, decision, defect, severity, zone, match,
 * reviewer, raised within, search) kept in the URL so a view can be shared or bookmarked.
 * Same data as the sidebar (the store polls GET /alerts).
 */
export default function Alerts() {
  const { alerts, gamesById } = useStore()
  const canReview = useAuth().can('reviewer')
  const nav = useNavigate()
  const [params, setParams] = useSearchParams()
  const [shown, setShown] = useState(PAGE)
  const get = (k: string, d = 'all') => params.get(k) ?? d
  const set = (k: string, d = 'all') => (v: string) => {
    const next = new URLSearchParams(params)
    if (v === d || v === '') next.delete(k); else next.set(k, v)
    setParams(next, { replace: true })
    setShown(PAGE)
  }

  const status = get('status', 'open') as Status
  const decision = get('decision')
  const defect = get('defect')
  const minSev = get('sev')
  const zone = get('zone')
  const game = get('game')
  const reviewer = get('reviewer')
  const since = get('since')
  const sort = get('sort', 'severity') as Sort
  const q = params.get('q') ?? ''

  const known = alerts.filter((a) => gamesById[a.gameId])
  const reviewers = [...new Set(known.map((a) => a.reviewedBy).filter((r): r is string => !!r))].sort()
  const gamesWithAlerts = [...new Set(known.map((a) => a.gameId))].map((id) => gamesById[id]).sort((a, b) => gameTitle(a).localeCompare(gameTitle(b)))

  const filtered = useMemo(() => {
    const ql = q.trim().toLowerCase()
    const cutoff = SINCE[since] ? Date.now() - SINCE[since] : null
    const list = known.filter((a) => {
      if (status !== 'all' && a.status !== status) return false
      if (decision !== 'all' && a.decision !== decision) return false
      if (defect !== 'all' && !a.detections.some((d) => d.type === defect)) return false
      if (minSev !== 'all' && worstSev(a.detections) < Number(minSev)) return false
      if (zone === 'none' ? a.zone !== null : zone !== 'all' && a.zone !== zone) return false
      if (game !== 'all' && a.gameId !== game) return false
      if (reviewer !== 'all' && a.reviewedBy !== reviewer) return false
      if (cutoff !== null && new Date(a.createdAt).getTime() < cutoff) return false
      if (ql) {
        const g = gamesById[a.gameId]
        if (!`${gameTitle(g)} ${g.league} ${g.venue} ${g.sport}`.toLowerCase().includes(ql)) return false
      }
      return true
    })
    const by: Record<Sort, (a: Alert, b: Alert) => number> = {
      severity: (a, b) => worstSev(b.detections) - worstSev(a.detections) || b.createdAt.localeCompare(a.createdAt),
      newest: (a, b) => b.createdAt.localeCompare(a.createdAt),
      oldest: (a, b) => a.createdAt.localeCompare(b.createdAt),
      reviewed: (a, b) => (b.reviewedAt ?? '').localeCompare(a.reviewedAt ?? ''),
    }
    return list.sort(by[sort])
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [alerts, gamesById, status, decision, defect, minSev, zone, game, reviewer, since, sort, q])

  const count = (s: Status) => known.filter((a) => s === 'all' || a.status === s).length
  const confirmed = filtered.filter((a) => a.decision === 'confirmed').length
  const dismissed = filtered.filter((a) => a.decision === 'dismissed').length
  const filtering = [...params.keys()].some((k) => k !== 'status' && k !== 'sort')
  const clear = () => setParams(status === 'open' ? {} : { status }, { replace: true })
  const sel = `${inputCls} pr-7`

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="font-display text-xl font-bold uppercase tracking-wide">Alerts</h1>
        <Segmented value={status} onChange={set('status', 'open')} options={[
          { value: 'open', label: `Open (${count('open')})` },
          { value: 'reviewed', label: `Reviewed (${count('reviewed')})` },
          { value: 'all', label: `All (${count('all')})` },
        ]} />
        <div className="ml-auto flex items-center gap-2 text-xs text-text-secondary">
          <span className="tabular-nums">{filtered.length} shown{status !== 'open' && (confirmed + dismissed) > 0 ? ` · ${confirmed} confirmed · ${dismissed} dismissed` : ''}</span>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2" role="search">
        <label className="relative">
          <span className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-text-muted"><IconSearch className="h-3.5 w-3.5" /></span>
          <input value={q} onChange={(e) => set('q', '')(e.target.value)} placeholder="Search matches" aria-label="Search matches" className={`${inputCls} w-52 pl-8`} />
        </label>
        <select aria-label="Match" value={game} onChange={(e) => set('game')(e.target.value)} className={sel}>
          <option value="all">All matches</option>
          {gamesWithAlerts.map((g) => <option key={g.id} value={g.id}>{gameTitle(g)} · {g.date}</option>)}
        </select>
        <select aria-label="Defect" value={defect} onChange={(e) => set('defect')(e.target.value)} className={sel}>
          <option value="all">Any defect</option>
          {DEFECT_TYPES.map((d) => <option key={d} value={d}>{d}</option>)}
        </select>
        <select aria-label="Minimum severity" value={minSev} onChange={(e) => set('sev')(e.target.value)} className={sel} title="Severity is the image-level rating, not validated per defect">
          <option value="all">Any severity</option>
          {[2, 3, 4, 5].map((s) => <option key={s} value={s}>Severity {s}+</option>)}
        </select>
        <select aria-label="Zone" value={zone} onChange={(e) => set('zone')(e.target.value)} className={sel} title="Strongest heat-map zone of the alerted frame">
          <option value="all">Any zone</option>
          {ZONES.map((z) => <option key={z} value={z}>{zoneLabel(z)}</option>)}
          <option value="none">No zone</option>
        </select>
        {status !== 'open' && (
          <>
            <select aria-label="Decision" value={decision} onChange={(e) => set('decision')(e.target.value)} className={sel}>
              <option value="all">Any decision</option>
              <option value="confirmed">Confirmed</option>
              <option value="dismissed">Dismissed</option>
            </select>
            <select aria-label="Reviewer" value={reviewer} onChange={(e) => set('reviewer')(e.target.value)} className={sel}>
              <option value="all">Any reviewer</option>
              {reviewers.map((r) => <option key={r} value={r}>{r}</option>)}
            </select>
          </>
        )}
        <select aria-label="Raised" value={since} onChange={(e) => set('since')(e.target.value)} className={sel}>
          <option value="all">Any time</option>
          <option value="24h">Last 24 h</option>
          <option value="7d">Last 7 days</option>
          <option value="30d">Last 30 days</option>
        </select>
        <select aria-label="Sort" value={sort} onChange={(e) => set('sort', 'severity')(e.target.value)} className={sel}>
          <option value="severity">Worst first</option>
          <option value="newest">Newest first</option>
          <option value="oldest">Oldest first</option>
          <option value="reviewed">Recently reviewed</option>
        </select>
        {filtering && <button className={btnGhostRow} onClick={clear}>Clear filters</button>}
      </div>

      {filtered.length === 0 ? (
        <EmptyState action={filtering ? <button className={btnGhost} onClick={clear}>Clear filters</button> : undefined}>
          {filtering ? 'No alerts match these filters.' : status === 'open' ? 'No open alerts.' : 'No alerts.'}
        </EmptyState>
      ) : (
        <>
          <AlertTable
            alerts={filtered.slice(0, shown)}
            gamesById={gamesById}
            showGame={game === 'all'}
            canReview={canReview}
            onOpen={(a) => nav(`/games/${a.gameId}?frame=${a.frameIndex}&alert=${a.id}`)}
          />
          {filtered.length > shown && (
            <div className="flex justify-center">
              <button className={btnGhost} onClick={() => setShown((n) => n + PAGE)}>Show {Math.min(PAGE, filtered.length - shown)} more of {filtered.length - shown}</button>
            </div>
          )}
        </>
      )}
    </div>
  )
}
