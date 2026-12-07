import { useState } from 'react'
import { ApiError, errorMessage } from '../api'
import { FRAME_INTERVAL_SEC, clockLabel, dateTimeLabel, gameTitle } from '../data/format'
import { zoneLabel, type Alert, type Game } from '../data/types'
import { useStore } from '../store'
import FrameThumb from './FrameThumb'
import TeamCrest from './TeamCrest'
import { DefectPill, Pill, btnGhostRow, btnPrimarySm } from './ui'

/** Review status of an alert, with who decided and when. */
export function ReviewCell({ a }: { a: Alert }) {
  if (a.status === 'open') return <Pill tone="yellow">open</Pill>
  return (
    <div className="flex flex-col gap-0.5">
      <span>{a.decision === 'confirmed' ? <Pill tone="green">confirmed</Pill> : <Pill tone="neutral">dismissed</Pill>}</span>
      <span className="text-[11px] text-text-muted">
        {a.reviewedBy ?? 'unknown'}{a.reviewedAt ? ` · ${dateTimeLabel(a.reviewedAt)}` : ''}
      </span>
    </div>
  )
}

/**
 * Alerts as a table: frame, (match), match time, defects, zone, review status with reviewer and
 * time, and Confirm / Dismiss for reviewers. Reviews are version-checked by the store; a failed
 * save shows its reason and a retry on that row.
 */
export default function AlertTable({ alerts, gamesById, showGame, canReview, onOpen }: {
  alerts: Alert[]
  gamesById: Record<string, Game>
  showGame: boolean
  canReview: boolean
  onOpen: (a: Alert) => void
}) {
  const { reviewAlert } = useStore()
  const [saving, setSaving] = useState<string | null>(null)
  const [failing, setFailing] = useState<{ id: string; decision: 'confirmed' | 'dismissed'; message: string } | null>(null)
  const review = async (a: Alert, decision: 'confirmed' | 'dismissed') => {
    setSaving(a.id)
    try {
      await reviewAlert(a, decision)
      setFailing(null)
    } catch (e) {
      const message = e instanceof ApiError && e.status === 409 ? `Save failed: ${e.message}` : `Save failed (${errorMessage(e)}). The alert stays open.`
      setFailing({ id: a.id, decision, message })
    } finally {
      setSaving(null)
    }
  }
  const th = 'px-3 py-2 font-medium'
  return (
    <div className="overflow-x-auto rounded-xl border border-border-subtle bg-bg-card">
      <table className="w-full text-xs">
        <thead className="text-left text-[10px] uppercase tracking-wide text-text-muted">
          <tr className="border-b border-border-subtle">
            <th className={`${th} w-28`}><span className="sr-only">Frame</span></th>
            {showGame && <th className={th}>Match</th>}
            <th className={th} title="Time into the match of the alert's worst frame">Match time</th>
            <th className={th}>Defects</th>
            <th className={th} title="Strongest heat-map zone of the alerted frame (not validated against labeled locations)">Zone</th>
            <th className={th}>Review</th>
            {canReview && <th className={th}><span className="sr-only">Actions</span></th>}
          </tr>
        </thead>
        <tbody>
          {alerts.map((a) => {
            const g = gamesById[a.gameId]
            return (
              <tr key={a.id} className="border-b border-border-subtle align-top last:border-0 transition-colors hover:bg-bg-card-hover">
                <td className="px-3 py-2">
                  <button onClick={() => onOpen(a)} className="block w-24 overflow-hidden rounded-md border border-border-subtle focus:outline-none focus:ring-1 focus:ring-accent" aria-label={`Open alert at ${clockLabel(a.frameIndex * FRAME_INTERVAL_SEC)}`}>
                    <FrameThumb imageUrl={a.thumbUrl ?? a.imageUrl} label={`Alerted frame ${a.frameIndex}`} />
                  </button>
                </td>
                {showGame && (
                  <td className="px-3 py-2">
                    {g ? (
                      <button onClick={() => onOpen(a)} className="flex items-center gap-1.5 text-left hover:underline focus:outline-none focus:ring-1 focus:ring-accent rounded">
                        <TeamCrest team={g.home} size={14} /><TeamCrest team={g.away} size={14} />
                        <span className="font-medium">{gameTitle(g)}</span>
                      </button>
                    ) : <span className="text-text-muted">{a.gameId}</span>}
                    {g && <div className="mt-0.5 text-[11px] text-text-muted">{[g.sport, g.date].filter(Boolean).join(' · ')}</div>}
                  </td>
                )}
                <td className="px-3 py-2 tabular-nums">
                  <button onClick={() => onOpen(a)} className="hover:underline">{clockLabel(a.frameIndex * FRAME_INTERVAL_SEC)}</button>
                  <div className="text-[11px] text-text-muted" title={`Raised ${dateTimeLabel(a.createdAt)}`}>{a.raisedAt}</div>
                </td>
                <td className="px-3 py-2"><div className="flex flex-wrap gap-1.5">{a.detections.map((d) => <DefectPill key={d.type} d={d} />)}</div></td>
                <td className="px-3 py-2">{a.zone ? zoneLabel(a.zone) : <span className="text-text-muted" title="No heat map for this frame (global defect or not localized), or its signal is spread across the frame. It does not mean the frame is clean.">—</span>}</td>
                <td className="px-3 py-2"><ReviewCell a={a} /></td>
                {canReview && (
                  <td className="px-3 py-2 text-right">
                    {a.status === 'open' && (
                      <div className="flex justify-end gap-2">
                        <button className={btnPrimarySm} disabled={saving === a.id} onClick={() => review(a, 'confirmed')}>Confirm</button>
                        <button className={btnGhostRow} disabled={saving === a.id} onClick={() => review(a, 'dismissed')}>Dismiss</button>
                      </div>
                    )}
                    {failing?.id === a.id && (
                      <div className="mt-1.5 flex items-center justify-end gap-2 text-red-400">
                        <span>{failing.message}</span>
                        {a.status === 'open' && <button className={btnGhostRow} disabled={saving === a.id} onClick={() => review(a, failing.decision)}>Retry</button>}
                      </div>
                    )}
                  </td>
                )}
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
