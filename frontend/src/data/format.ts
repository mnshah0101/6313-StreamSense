/** Formatting helpers: titles, match clock, wall clock, sizes, API timestamps. */
import type { Game, Job } from './types'

/** The worker samples one frame every 5 s (STREAMSENSE_API_FRAME_INTERVAL_SEC). */
export const FRAME_INTERVAL_SEC = 5

export function gameTitle(g: Pick<Game, 'home' | 'away'>): string {
  return `${g.home} vs ${g.away}`
}

/** Seconds into the match -> "4:05" or "1:04:05". */
export function clockLabel(sec: number): string {
  const s = Math.max(0, Math.floor(sec))
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  const ss = String(s % 60).padStart(2, '0')
  return h > 0 ? `${h}:${String(m).padStart(2, '0')}:${ss}` : `${m}:${ss}`
}

/** Match start "7:30 PM" + offset -> "8:04 PM" (same rule as the API's wall_clock). */
export function wallClock(game: Pick<Game, 'startTime'>, tSec: number): string {
  const m = /^(\d{1,2}):(\d{2})\s*(AM|PM)?$/i.exec(game.startTime.trim())
  if (!m) return `+${clockLabel(tSec)}`
  let h24 = Number(m[1])
  if (m[3]) h24 = (h24 % 12) + (m[3].toUpperCase() === 'PM' ? 12 : 0)
  const minutes = (h24 * 60 + Number(m[2]) + Math.floor(tSec / 60)) % (24 * 60)
  const hh = Math.floor(minutes / 60)
  const h12 = hh % 12 === 0 ? 12 : hh % 12
  return `${h12}:${String(minutes % 60).padStart(2, '0')} ${hh >= 12 ? 'PM' : 'AM'}`
}

/** "2026-12-07" (a calendar date, no time zone) -> "Dec 7, 2026". */
export function dateLabel(iso: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso)
  if (!m) return iso
  const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]))
  return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })
}

/** API timestamp (UTC ISO) -> local "Dec 7, 8:23 PM". */
export function dateTimeLabel(iso: string): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
}

/** API timestamp -> local "8:23 PM" today, else "Dec 7, 8:23 PM". */
export function timeLabel(iso: string): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  if (d.toDateString() === new Date().toDateString()) {
    return d.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })
  }
  return dateTimeLabel(iso)
}

/** Today's local date as YYYY-MM-DD. */
export function todayIso(): string {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

/** Bytes -> "898 MB" / "1.4 GB". */
export function mbLabel(bytes: number): string {
  const mb = bytes / (1024 * 1024)
  if (mb >= 1024) return `${(mb / 1024).toFixed(1)} GB`
  return `${mb >= 10 ? Math.round(mb) : mb.toFixed(1)} MB`
}

function etaLabel(sec: number): string {
  if (sec < 60) return '<1 min left'
  const min = Math.round(sec / 60)
  return min < 60 ? `~${min} min left` : `~${Math.floor(min / 60)} h ${min % 60} min left`
}

/** A job heartbeat older than this means the worker may have stopped (its lease will expire). */
const STALE_SEC = 90

/** What a job is doing, in one line: "Analyzing · 32 / 269 · ~3 min left". */
export function jobStatusLine(job: Job | undefined): { text: string; progress: number | null; stale: boolean } {
  if (!job) return { text: '', progress: null, stale: false }
  const beat = job.heartbeatAt ? new Date(job.heartbeatAt).getTime() : null
  const stale = job.status === 'running' && beat !== null && Date.now() - beat > STALE_SEC * 1000
  const progress = job.totalFrames ? Math.min(1, job.doneFrames / job.totalFrames) : null
  switch (job.stage) {
    case 'queued':
      return { text: job.queuePosition ? `Queued · #${job.queuePosition} in line` : 'Queued', progress: null, stale: false }
    case 'paused':
      return { text: `Paused for a shorter job · ${job.doneFrames} / ${job.totalFrames}`, progress, stale: false }
    case 'downloading':
      return { text: `Downloading${job.stageDetail ? ` · ${job.stageDetail}` : ''}`, progress: job.stageProgress, stale }
    case 'checking':
      return { text: 'Checking video', progress: null, stale }
    case 'finishing':
      return { text: 'Finishing', progress: 1, stale }
    case 'analyzing': {
      const parts = ['Analyzing', `${job.doneFrames} / ${job.totalFrames}`]
      if (job.etaSec != null) parts.push(etaLabel(job.etaSec))
      return { text: stale ? `${parts.join(' · ')} · no heartbeat` : parts.join(' · '), progress, stale }
    }
    default:
      return { text: job.status === 'running' ? 'Starting' : job.status === 'queued' ? 'Queued' : job.status, progress, stale }
  }
}
