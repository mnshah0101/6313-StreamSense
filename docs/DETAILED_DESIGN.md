# StreamSense Detailed Design

**Version 2.0, as built** · December 8, 2026 · Team 6313, Parallax: Moksh Shah, Thomas Li,
Rui Chang Lyu · Client: PlayOn

This document describes StreamSense as delivered in release 1.0. It replaces Detailed Design V1
(October 4, 2026), which described the plan; section 10 lists what changed. Install steps are in
[INSTALL.md](../INSTALL.md) and release notes in the [README](../README.md).

## 1. Introduction

### 1.1 Background

PlayOn streams high school sports from cameras installed at venues, usually with nobody watching
the picture. When a lens smears, glare blows out the image or the lights go down, the problem is
usually noticed by viewers, after the moment is lost. Crews already label such defects by hand.

### 1.2 What StreamSense does

StreamSense analyzes match recordings and reports image-quality problems frame by frame:

1. A reviewer uploads a recording (or an image) with the game details.
2. A GPU worker samples one frame every 5 seconds and checks each with a fine-tuned
   vision-language model. Frames it flags also get the defect names, a severity and an explanation.
3. Runs of bad frames above the alert threshold become alerts; heat maps show where in the frame the
   model's evidence is.
4. Reviewers confirm or dismiss alerts and give feedback that can feed a future training set.

### 1.3 Requirements that shaped the design

| Requirement | Source | Design response |
| --- | --- | --- |
| Under 5 s of model time per sampled frame (one frame every 5 s) | Client | Score every frame with one forward pass; generate text only for flagged frames, in batches |
| Precision first: a false alarm can take down a healthy stream | Client | Thresholds chosen on validation for a precision target; versioned thresholds |
| Footage and labels are confidential | Client NDA | Private S3 media behind short-lived signed links; nothing client-derived in Git |
| Results must be trustworthy and traceable | Team | Locked game-level test split; every result records its model and threshold version |
| Long recordings (up to 10 hours) and several GPUs | Client, course demo | Leased job queue with resume, shortest-remaining-work scheduling |

## 2. Static system architecture

![StreamSense system design](../system-design.png)

### 2.1 Components

| Component | Technology | Responsibility |
| --- | --- | --- |
| Web app | React 19, TypeScript, Vite, Tailwind; hosted on Vercel | All screens. Talks only to the API through the same-origin `/api` proxy |
| API | Python 3.11, FastAPI, SQLAlchemy; AWS EC2 behind Caddy (HTTPS) | Accounts, games, uploads, jobs, alerts, feedback, thresholds, metrics. Never runs the model in a request |
| Database | PostgreSQL (Neon); SQLite for local development | Job queue, results, alerts, reviews, users, model and threshold versions |
| Media store | Private S3 bucket (local disk in development) | Videos, sampled frames, thumbnails, heat-map images |
| GPU worker | Python, PyTorch, Transformers, PEFT; any 24 GB NVIDIA GPU (Georgia Tech PACE, cloud) | Claims jobs, decodes video, runs the model, writes results batch by batch, raises alerts, makes heat maps |
| Model research | `ml/`: Hydra configs, PyTorch, MLflow (local) | Data audit, locked split, training, evaluation, benchmarks |

### 2.2 Why this architecture

- **The API never waits on the model.** Analysis takes minutes; requests must take milliseconds. The
  API writes a queued job and returns `202`; workers do the rest. The database is the only meeting
  point, so a worker can run anywhere that reaches the database and the bucket.
- **Uploads skip the API.** Videos up to 20 GB go straight from the browser to S3 in 64 MB parts,
  four at a time, so the small API server never carries the bytes.
- **One queue, many GPUs.** PACE GPUs, a cloud GPU and a rented GPU all run the same worker against
  the same queue; adding capacity means starting another worker.

### 2.3 Repository layout

```
backend/app/        main.py (app), routers/ (HTTP), worker.py, scheduler.py, services.py
                    (alerts, stretches), regions.py (heat-map descriptors), inference/ (model
                    backends), media.py (local / S3), auth.py, models.py (tables), schemas.py
backend/scripts/    aws_api.py (deploy), pace_up.sh, pace_workers.sh, bench.py, recompute_alerts.py
frontend/src/       pages/ (screens), components/, api.ts (typed client), store.tsx (polling state)
ml/streamsense/     data/ (ingest, split, taxonomy), models/ (VLM adapter, CNN), train/, eval/
ml/conf/            Hydra configs: data, model, prompt, train, experiment
```

## 3. Dynamic behaviour

### 3.1 From upload to alert

1. **Upload:** `POST /uploads` returns presigned part URLs; the browser uploads the parts; `POST
   /uploads/{id}/complete` assembles them, creates the game and queues a job. (Local storage uses
   `POST /analyses` with a multipart body instead.)
2. **Claim:** a worker picks the next job (section 3.3) with one conditional update: set it to
   running, owned by this worker, lease 120 s from now, *only if it is still queued*. If two workers
   race, one update matches and the other tries the next job.
3. **Check:** the worker probes and decode-checks the video (bad media fails at once with a stable
   error code), makes a poster, and samples one frame every 5 s with 8 parallel decoders.
4. **Score:** each batch is scored in one forward pass (section 6.4). Image preparation for the next
   batch runs on the CPU while the GPU scores this one.
5. **Describe:** frames at or above the issue-score cutoff are described: defects, severity and an
   explanation are generated. Flagged frames from several batches are described together (up to 48
   at a time on a 24 GB GPU), and at most that many frames are held back.
6. **Save:** frames are written to the media store before their rows commit, so a row never points
   at a missing image. Results commit batch by batch with the renewed lease.
7. **Alert:** after each batch, flagged frames are grouped into stretches (a one-frame gap does not
   split a stretch). A stretch whose worst frame clears the severity threshold and that has at
   least 2 consecutive flagged samples raises one alert, which follows the stretch's worst frame while
   it is open.
8. **Heat maps:** spatial defects get an occlusion heat map: every flagged frame on short media, the
   alerted frames on long matches.
9. **Progress:** the job records its stage ("downloading", "checking", "analyzing"), frames done and
   an ETA; the web app polls it every 1.5 s and fetches new frames as they land.

### 3.2 Leases, crashes and retries

- A worker owns a job only while its lease is current. The lease is extended after every batch, in
  the same transaction as the batch's results, so progress and ownership always move together.
- Before each batch the worker checks the job is still running and still its own; a cancelled or
  re-claimed job stops it.
- If a worker dies, its lease expires. Before claiming, every worker re-queues expired jobs; the next
  claim resumes from the last committed frame (`done_frames`), so finished work is not redone.
- Each claim counts as an attempt; a job fails after 3. A job paused for a shorter one (3.3) gets its
  attempt back.

### 3.3 Scheduling

Workers take the queued job with the **least video left to analyze** (shortest remaining work
first), which minimizes average waiting time. Waiting jobs gain priority over time so long matches
never starve. Between batches, a busy worker pauses its job (results so far are saved) if every GPU is
busy and a waiting job has under half its remaining work. Guards: only the job with the most work
left pauses, never one nearly done, at most 3 pauses per job, and never while another GPU is idle.

### 3.4 Review

Confirming or dismissing an alert is a conditional update on the alert's version: a stale version
returns `409 Conflict`, so two reviewers cannot overwrite each other. A review never changes the
model's output; the original detections are kept beside the decision, the reviewer and the time.

## 4. Data storage design

### 4.1 Database tables

| Table | Holds |
| --- | --- |
| `users`, `sessions` | Accounts (role, active flag) and hashed session tokens with expiry |
| `games` | One match: teams, sport, venue, camera, date, status, its media key and poster |
| `uploads` | Direct-to-S3 multipart uploads before they become a game and a job |
| `jobs` | One analysis: status, lease and owner, attempts, stage and heartbeat, model and threshold version, speed statistics |
| `frames` | One sampled frame and its prediction: timestamp, image keys, issue score, defects (JSON), explanation, raw model output, model version |
| `localizations` | Heat maps per frame: method and version, status (available, unsupported, failed), hot region, the tile grid, image key |
| `model_versions` | The exact model behind every result: base model, revision, run, scoring method |
| `threshold_versions` | Immutable alert policies: issue-score cutoff and severity cutoff |
| `alerts` | One per defect stretch: worst frame, detections, original model output, status, decision, reviewer, review time, version |
| `feedback` | Reviewer labels: correct, incorrect or missed, with defect, severity, region and note |
| `model_runs`, `bench_runs` | Imported evaluation summaries and inference benchmarks |
| `workers` | GPU worker heartbeats for the Status page |

Every frame, alert and job points to the model version and threshold version that produced it.
Publishing a threshold creates a new version; old results keep theirs.

### 4.2 Media files

The database stores keys only; files live in the private media store:

```
games/<gameId>/video/<random>.mp4          uploaded video or image
games/<gameId>/poster.jpg                  640 x 360 poster
games/<gameId>/runs/<jobId>/000123.jpg     sampled frame (+ _thumb.jpg 320 x 180, _heat.png overlay)
```

The browser reads media only through `/media/...` after a permission check; with S3 that is a
redirect to a short-lived signed URL. Deleting a game deletes its media.

### 4.3 What stays out of the system's public surfaces

Client footage, labels, predictions and model checkpoints are never in Git. Training data and the
locked split live on private storage; the repository holds code, configuration, synthetic test data
and aggregate results only.

## 5. Interfaces

### 5.1 HTTP API

JSON is camelCase. Errors are `{"error": {"code", "message"}, "requestId"}` with stable codes.
Every route declares its minimum role: viewer, reviewer or admin.

| Area | Endpoints |
| --- | --- |
| Auth | `POST /auth/login`, `POST /auth/logout`, `GET /auth/me`, `POST /auth/password`; admin: `GET/POST /users`, `PATCH /users/{id}`, `POST /users/{id}/password` |
| New analysis | `POST /uploads`, `POST /uploads/{id}/complete`, `POST /uploads/{id}/abort`, `POST /analyses` |
| Games | `GET /games`, `GET/POST/PATCH/DELETE /games/{id}`, `GET /games/{id}/frames`, `GET /games/{id}/frames/{i}`, `GET /games/{id}/regions` |
| Jobs | `GET /jobs`, `GET /jobs/{id}`, `POST /jobs/match` (re-run), `POST /jobs/{id}/cancel` |
| Review | `GET /alerts`, `POST /alerts/{id}/review`, `GET/POST /feedback`, `DELETE /feedback/{id}`, `GET /feedback/summary`, `GET /feedback/export.csv`, `POST /feedback/fine-tune` |
| Model | `GET /model`, `GET /runs`, `GET /runs/{id}`, `POST /runs/import`, `DELETE /runs/{id}`, `GET /thresholds/current`, `GET /thresholds`, `POST /thresholds`, `GET /bench` |
| Media | `GET /media/frames/{id}`, `/media/frames/{id}/thumb`, `/media/overlays/{id}`, `/media/games/{id}/poster` |
| Operations | `GET /health` (public), `GET /status` |

### 5.2 Model backend interface

The worker talks to a model through `app/inference/base.py`: `score(images)` returns P(issue) per
frame; `describe(images, scores)` returns defects, severity and explanation for flagged frames;
`prepare(images)` does CPU-side preparation ahead of time; `localize(image)` returns a heat-map grid.
Two backends exist: `dummy` (pixel statistics, for tests and GPU-free demos) and `streamsense` (the
trained model, rebuilt from its run's `run_record.json`).

## 6. Model design and evaluation

### 6.1 Data and split

- Labelled still frames from client match footage: each label says valid problem, not a problem or
  duplicate, with defect terms, a severity 1 to 5 and the labeller's description.
- Raw defect words are normalized (for example "blurry" to "blur") and mapped to 8 crew classes:
  blur and lens smear, overexposure, white balance and saturation, low light, miscalibration,
  stitching and black patch, weather, other.
- **Split by game:** train 849 frames from 106 games, validation 184 from 22, locked test 186 from 24.
  Games that share an identical image stay together, so a duplicate never crosses splits.
- **Locked test:** its frame list is hashed; training refuses to run if it changes, and it was
  evaluated once, on the final model. Models, prompts and thresholds were chosen on validation only.

### 6.2 Model

Qwen3-VL-4B-Instruct at a pinned revision, fine-tuned with LoRA (rank 16, alpha 32, dropout 0.05) on
every attention and MLP projection of language layers 0 to 17. The vision encoder and the projector
stay frozen. Frames enter at 896 x 504, about 800 tokens with the prompt.

### 6.3 Prompt and output

The system prompt asks for one JSON object (`quality_issue`, `issues`, `severity`, `explanation`,
`confidence`, `metadata`) using the normalized terms and crew classes; the user turn carries the frame,
the term list, the crew classes and the term mapping. The answer is started for the model with the
fixed prefix `{"quality_issue":`, so its next token must be `true` or `false`.

### 6.4 Two inference paths

- **Score** (every frame): one forward pass; P(issue) is the probability of `true` against `false`
  at the forced position, computed in fp32. No text is generated.
- **Describe** (flagged frames): the same input, with the first token forced to agree with the score's
  decision, then up to 128 generated tokens of JSON.

### 6.5 Training loss

Supervised fine-tuning on the answer tokens only (prompt, image and prefix are masked; unknown
severities are masked too), plus an extra term on the true/false token, which is about 1 of 50 answer
tokens and otherwise barely trains:

```math
L_i = \frac{1}{|A_i|}\sum_{t \in A_i} -\log p_\theta(y_t \mid y_{<t}, x_i) \;+\; \lambda_{\text{dec}}\left(-\log p_\theta(y_{t_0} \mid x_i)\right)
```

with λ_dec = 1. Learning rate 2e-4 (cosine, 5% warmup), batch 8, up to 3 epochs, bf16; the checkpoint
with the best recall at 90% precision on validation is kept. About 80 runs were compared (model
families, LoRA styles, resolutions, losses, batch and learning-rate grid, 4 seeds); all are in
`ml/docs/EXPERIMENT_LOG.md`.

### 6.6 Heat maps and region descriptors

The occlusion heat map greys out each of 24 tiles (4 x 6) and measures how much the issue score
drops (25 forward passes). `app/regions.py` turns the stored grid into words and numbers: the 3 x 3
zone with the most signal (named only if it holds at least 20%, so an even spread is "no single
zone"), its share, how much of the frame is at least half the peak (localized up to 15%, widespread
over 40%), and the signal's centre. `GET /games/{id}/regions` counts dominant zones over a match.
Global defects (lighting, weather) get no heat map, and a missing heat map never means a clean frame.

### 6.7 Results

| Locked test (186 frames, 24 games, run once) | Default threshold 0.5 | Precision-first threshold 0.66 |
| --- | --- | --- |
| Precision | 0.80 | 0.965 |
| Recall | 0.69 | 0.585 |
| Average precision (threshold-free) | 0.887 [0.794, 0.952] | 0.887 |

ROC-AUC 0.851. Naming the specific defect is harder (class F1 about 0.37). Severity comes from
image-level labels and is reported as not validated per defect.

## 7. Performance

Measured with `backend/scripts/bench.py` on one NVIDIA RTX 4090 (24 GB), December 8 code, 64
validation frames, 8 CPU threads. Default = LoRA kept separate (what the app runs); merged = LoRA
folded into the base weights (opt-in; about 10% faster checks, 25% faster descriptions, 1 of 184
validation decisions changes).

| Seconds per frame, p95 | Batch 1 | 4 | 8 | 16 | 32 |
| --- | --- | --- | --- | --- | --- |
| Check (default) | 0.17 | 0.13 | 0.14 | 0.14 | 0.13 |
| Check as the worker runs it (default, average) | 0.11 | 0.09 | 0.10 | 0.10 | 0.10 |
| Check and describe (default) | 6.43 | 1.81 | 1.01 | 0.63 | 0.45 |
| Check (merged) | 0.14 | 0.12 | 0.12 | 0.12 | 0.12 |
| Check and describe (merged) | 4.16 | 1.25 | 0.86 | 0.48 | 0.35 |

Heat map: 2.8 s per flagged frame. Model load: 9 s with the weights cached.

**Time depends on how many frames are flagged.** End to end on real game video with the LoRA merged,
checking only costs 77.5 ms per frame and 97.5% flagged costs 344 ms per frame; the rows between are
interpolated, and the last column is scaled to the default configuration from the benchmark ratios.

| Frames flagged | Per frame | 2-hour video (1,440 frames) | Faster than real time | Default configuration |
| --- | --- | --- | --- | --- |
| 0% | 0.08 s | 1.9 min | 65× | 2.0 min |
| 25% | 0.15 s | 3.5 min | 34× | 4.2 min |
| 50% | 0.21 s | 5.1 min | 23× | 6.3 min |
| 75% | 0.28 s | 6.8 min | 18× | 8.5 min |
| 100% | 0.35 s | 8.4 min | 14× | 10.6 min |

Before the December fixes, the same GPU managed 2.3 frames/s: on a 255-core shared host, PyTorch and
FFmpeg started one thread per core and starved the GPU. Production matches analyzed in November on a
PACE RTX PRO 6000 Blackwell took 132 to 263 s for 201 to 269 frames (1.0 to 1.5 frames/s, with 65% to
96% of frames flagged). Only one GPU was measured per run; jobs are independent, so more GPUs add
throughput, but that is not measured.

## 8. Security and privacy

- **Accounts:** email and password, scrypt-hashed; sessions are random tokens in HttpOnly,
  SameSite=Lax cookies, and only a SHA-256 of each token is stored. Changing a role, deactivating a
  user or resetting a password revokes their sessions at once. One active admin always remains.
- **Requests:** every change made with a session cookie needs the `X-Requested-With` header (CSRF);
  failed sign-ins are throttled per email and client.
- **Roles:** viewer (reads everything), reviewer (uploads, reviews, feedback), admin (users,
  thresholds, deletion). The API enforces them; the web app hides controls a role cannot use.
- **Media:** private bucket, no public URLs, signed links that expire in minutes; the API's cloud role
  is limited to the bucket's prefix.
- **Secrets** live in `.env` files and instance roles, never in Git.

## 9. Deployment

| Piece | Where | How it is updated |
| --- | --- | --- |
| Web app | Vercel (`streamsense-nine.vercel.app`) | `npx vercel deploy --prod` from `frontend/` |
| API | AWS EC2 t3.small, Caddy HTTPS on `<elastic-ip>.sslip.io` | `python backend/scripts/aws_api.py update` |
| Database | Neon Postgres (us-east-2) | Managed; new columns added at API startup |
| Media | Private S3 bucket | Managed |
| GPU workers | Georgia Tech PACE (Slurm, `pace_workers.sh`), rented or cloud GPUs (process manager) | `git pull` and restart the worker |

## 10. Changes since Detailed Design V1

| V1 plan (October 4) | As built | Why |
| --- | --- | --- |
| Video stored in Vercel Blob | Private S3 with direct multipart uploads | 20 GB uploads, signed links, one store shared by every worker |
| GPU compute provided by the client, most likely on EC2 | Any 24 GB GPU; Georgia Tech PACE and a rented RTX 4090 in practice | No cloud GPU was available during the course; the leased queue makes a worker's location irrelevant |
| Sign-in through an identity provider (OIDC) | Email and password with server sessions; OIDC left as an extension | Fewer moving parts for the course; users and roles already fit OIDC |
| Separate prediction, defect, review and media tables | Predictions and defects folded into frames; reviews into alerts | Fewer joins on the hot paths; history kept in the same rows |
| A leased job queue with no ordering policy | Shortest remaining work first, with aging and pausing | Short clips would otherwise wait behind 10-hour matches |
| Overlay image with an optional written description | Overlay plus measured region descriptors (zone, share, extent, centre) and a per-match distribution | Tech Demo 1 feedback: describe where in the frame defects are |
| An alert review queue | Alerts sidebar plus an Alerts page with filters, and review history per match | Tech Demo 1 feedback |
