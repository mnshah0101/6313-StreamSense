/** API response shapes (camelCase), mirroring backend/app/schemas.py. */

export type DefectType = 'Blur' | 'Overexposure' | 'Low light' | 'Miscalibration' | 'Stitching' | 'Weather'
export const DEFECT_TYPES: DefectType[] = ['Blur', 'Overexposure', 'Low light', 'Miscalibration', 'Stitching', 'Weather']

/** Suggestions for the New Analysis form and catalog filters; free text is also accepted. */
export const SPORTS: string[] = ['Football', 'Basketball', 'Soccer', 'Baseball', 'Softball', 'Volleyball', 'Hockey', 'Lacrosse']
export const CAMERAS: string[] = ['Main', 'Wide', 'End zone', 'Sideline', 'Panoramic']

export const ROLES = ['viewer', 'reviewer', 'admin'] as const
export type Role = (typeof ROLES)[number]
export function roleAtLeast(role: string | undefined | null, min: Role): boolean {
  if (!role) return false
  return ROLES.indexOf(role as Role) >= ROLES.indexOf(min)
}

export interface User {
  id: number
  email: string
  name: string
  role: Role
  active: boolean
  createdAt: string
  lastLoginAt: string | null
}

export interface Detection {
  type: DefectType
  severity: number | null
  /** "image" = copied from the image-level rating, not validated per defect. */
  severitySource?: 'model' | 'image' | 'unavailable' | null
  locationText?: string | null
}

/** Highest severity in a list of detections (0 when none). */
export function worstSev(dets: Detection[]): number {
  return dets.reduce((m, d) => Math.max(m, d.severity ?? 0), 0)
}

export interface Heat { cx: number; cy: number; r: number }

export interface Stretch {
  start: number
  end: number
  worst: number
  defects: Detection[]
  region?: string | null
  heat?: Heat | null
}

export type GameStatus = 'live' | 'analyzed' | 'processing' | 'queued' | 'no-video'

export interface Game {
  id: string
  home: string
  away: string
  sport: string
  league: string
  venue: string
  camera: string
  date: string
  startTime: string
  durationMin: number
  status: GameStatus
  hasVideo: boolean
  mediaKind: 'video' | 'image' | null
  totalFrames: number
  analyzedFrames: number
  flaggedFrames: number
  openAlerts: number
  posterUrl: string | null
  stretches: Stretch[]
}

/* ---- Where in the frame (heat-map descriptors; app/regions.py) ---- */

/** 3 x 3 zones, row-major: top-left .. bottom-right. */
export const ZONES = ['top-left', 'top-center', 'top-right', 'middle-left', 'middle-center', 'middle-right', 'bottom-left', 'bottom-center', 'bottom-right'] as const
export type Zone = (typeof ZONES)[number]
/** "top-left" -> "Top left", "middle-center" -> "Center". */
export function zoneLabel(z: string): string {
  const s = z === 'middle-center' ? 'center' : z.replace('-', ' ')
  return s.charAt(0).toUpperCase() + s.slice(1)
}
export type Extent = 'localized' | 'partial' | 'widespread'

/** The model's heat-map signal, described. Not validated against labeled regions. */
export interface RegionStats {
  /** null: no zone holds >= 20% of the signal (spread across the frame). */
  zone: Zone | null
  zoneLabel: string
  /** Share of the signal in that zone, 0..1. */
  zoneShare: number
  /** Share of the frame at >= half the peak signal, 0..1. */
  coverage: number
  extent: Extent
  centroid: { x: number; y: number }
  /** 3 x 3, sums to 1. */
  zoneShares: number[][]
}

export interface ZoneDistribution {
  frames: number
  /** 3 x 3: heat maps whose dominant zone is there. */
  zoneCounts: number[][]
  /** Heat maps where no zone stands out (spread across the frame). */
  noZone: number
  meanShares: number[][]
  extents: Record<Extent, number>
}

export interface RegionSummary extends ZoneDistribution {
  flaggedFrames: number
  /** available | unsupported | failed | not_requested -> flagged frames */
  heatmapStatus: Record<string, number>
  methods: string[]
  byDefect: Record<string, ZoneDistribution>
}

export interface HeatmapInfo {
  /** available | unsupported | failed | not_requested */
  status: string
  method?: string | null
  heat?: Heat | null
  regionBounds?: number[] | null
  locationText?: string | null
  overlayUrl?: string | null
  regions?: RegionStats | null
}

/** A sampled frame. Placeholders for frames not analyzed yet carry `pending: true`. */
export interface Frame {
  index: number
  tSec: number
  score: number
  detections: Detection[]
  pending?: boolean
  stretch?: Stretch
  schemaVersion?: string
  timestampMs?: number
  qualityIssue?: boolean
  explanation?: string | null
  heat?: Heat | null
  heatmap?: HeatmapInfo
  imageUrl?: string | null
  thumbUrl?: string | null
  width?: number | null
  height?: number | null
  latencyMs?: number | null
  localizeMs?: number | null
  modelId?: string | null
  parseFailed?: boolean
}

export interface Alert {
  id: string
  gameId: string
  frameIndex: number
  raisedAt: string
  detections: Detection[]
  modelOutput: Detection[]
  status: 'open' | 'reviewed'
  version: number
  thresholdId: number | null
  decision: 'confirmed' | 'dismissed' | null
  reviewedBy: string | null
  reviewedAt: string | null
  createdAt: string
  imageUrl: string | null
  thumbUrl: string | null
  /** The alerted frame's heat-map zone; null without a heat map or when no zone stands out. */
  zone: Zone | null
}

export type FeedbackKind = 'correct' | 'incorrect' | 'missed'

export interface FeedbackCreate {
  gameId: string
  frameIndex: number
  kind: FeedbackKind
  defect?: DefectType | null
  severity?: number | null
  region?: { x: number; y: number } | null
  note?: string | null
}

export interface Feedback extends FeedbackCreate {
  id: string
  reviewer: string | null
  createdAt: string
}

export interface FeedbackSummary {
  total: number
  correct: number
  incorrect: number
  missed: number
  observedPrecision: number | null
  minLabelsForFinetune: number
  canQueueFinetune: boolean
}

export type JobStatus = 'queued' | 'running' | 'done' | 'failed' | 'cancelled'

export interface Job {
  id: string
  label: string
  gameId: string | null
  kind: 'match'
  totalFrames: number
  doneFrames: number
  flaggedFrames: number
  status: JobStatus
  stage: string | null
  stageDetail: string | null
  stageProgress: number | null
  queuePosition: number | null
  etaSec: number | null
  heartbeatAt: string | null
  posterUrl: string | null
  failureCode: string | null
  error: string | null
  attempts: number
  hardware: string
  batchSize: number | null
  meanLatencyMs: number
  maxLatencyMs: number
  p50LatencyMs: number | null
  p95LatencyMs: number | null
  localizeMsTotal: number
  framesPerSec: number | null
  peakGpuMemMb: number | null
  modelId: string | null
  thresholdId: number | null
  createdAt: string
  startedAt: string | null
  finishedAt: string | null
}

export function jobActive(j: Job): boolean {
  return j.status === 'queued' || j.status === 'running'
}

export interface Analysis { game: Game; job: Job }

/** Game details sent with a new upload. */
export interface AnalysisMeta {
  home: string
  away: string
  sport: string
  league?: string
  venue?: string
  camera?: string
  date?: string
  startTime?: string
}

export interface Threshold {
  id: number
  alertThreshold: number
  issueScoreCutoff: number
  modelId: string | null
  calibrationRunId: number | null
  createdBy: string | null
  createdAt: string
}

export interface DefectMetric { p: number | null; r: number | null; support: number }

export interface ModelRun {
  id: number
  runId: string
  split: string
  precision: number | null
  recall: number | null
  f1: number | null
  ap: number | null
  published: boolean
  perDefect: Record<string, DefectMetric>
  calibration: number[][]
  tradeoff: Record<string, { precision: number; recall: number }>
  createdAt: string
}

/* ---- System status (GET /status) ---- */

export type StatusRange = '24h' | '7d' | '30d'

export interface GpuLive {
  id: string
  hardware: string
  modelId: string | null
  state: string
  jobId: string | null
  jobLabel: string | null
  jobProgress: number | null
  lastSeenAt: string
}

export interface StatusSummary {
  jobsDone: number
  jobsFailed: number
  successRate: number | null
  frames: number
  videoHours: number
  speedX: number | null
  fps: number | null
  latencyP50Ms: number | null
  latencyP95Ms: number | null
  queueWaitP50Sec: number | null
  queueWaitP95Sec: number | null
  turnaroundPerVideoHourMin: number | null
  peakGpuMemGb: number | null
}

export interface GpuStats {
  hardware: string
  jobs: number
  frames: number
  videoHours: number
  speedX: number | null
  fps: number | null
  latencyP50Ms: number | null
  latencyP95Ms: number | null
  peakGpuMemGb: number | null
  busyPct: number | null
}

export interface StatusPoint {
  t: string
  jobs: number
  failed: number
  frames: number
  videoHours: number
  speedX: number | null
  fps: number | null
  latencyP50Ms: number | null
  latencyP95Ms: number | null
  queueWaitSec: number | null
}

export interface SystemStatus {
  range: StatusRange
  bucketSec: number
  generatedAt: string
  live: { gpus: GpuLive[]; queued: number; running: number; oldestWaitSec: number | null }
  summary: StatusSummary
  byGpu: GpuStats[]
  series: StatusPoint[]
}
