# StreamSense

**Version 1.0 · December 8, 2026** · Team 6313, Parallax: Moksh Shah, Thomas Li and Rui Chang Lyu
(Chang) · Client: PlayOn · Course: CX 3803

StreamSense finds image-quality problems in sports video: blur and lens smear, over- and
under-exposure, white balance, miscalibration, stitching and weather. A reviewer uploads a match
recording; a GPU model checks one frame every 5 seconds, and the timeline fills in as results
arrive: which frames have a problem, what kind, how severe, and where in the picture, with alerts
to confirm or dismiss and feedback that can improve the next model.

| Document | What it is for |
| --- | --- |
| **[Installation guide](INSTALL.md)** | Prerequisites, download, build, install, run and troubleshooting |
| **[Detailed design (PDF)](docs/StreamSense-Detailed-Design.pdf)** | Architecture, data storage, interfaces, model and design decisions as built ([Markdown source](docs/DETAILED_DESIGN.md)) |
| [backend/README.md](backend/README.md), [frontend/README.md](frontend/README.md), [ml/README.md](ml/README.md) | Developer detail for each part |
| [ml/docs/EXPERIMENT_LOG.md](ml/docs/EXPERIMENT_LOG.md) | Every training and evaluation run |

**Live demo:** https://streamsense-nine.vercel.app (sign-in required; accounts are created by an
admin).

![StreamSense system design](system-design.svg)

## Release notes

### Version 1.0 (December 8, 2026), first release

**Analysis**

- **New Analysis:** upload an MP4 or MOV (up to 20 GB and 10 hours) or a JPG or PNG with the game
  details. Large files go straight from the browser to private S3 storage in parallel parts.
- **Frame checking:** one frame every 5 seconds is checked by a fine-tuned vision-language model
  (Qwen3-VL-4B with LoRA). Flagged frames also get the defect names, a severity (1 to 5) and a
  written explanation.
- **Live progress:** the timeline fills in while a job runs ("Analyzing · 32 / 269 · ~3 min left"),
  with the queue position while waiting.
- **Heat maps:** for spatial defects, an occlusion heat map shows where in the frame the model's
  evidence is, described in words: which ninth of the frame, its share of the signal, how much
  of the frame is affected, and its centre.
- **Defect locations:** per match, where in the frame problems cluster, overall and per defect.
- **Re-run:** re-analyze stored footage with the current model and threshold.

**Review**

- **Alerts:** one per run of consecutive bad frames above the alert threshold. Confirm or dismiss;
  decisions are final and version-checked, so two reviewers never overwrite each other.
- **Alerts page:** every alert across matches, filtered by status, decision, defect, severity,
  frame zone, match, reviewer and time raised; filters live in the URL so a view can be shared.
- **Alerts sidebar:** the bell in the nav, with a badge for new alerts.
- **Review history:** each match lists its open and reviewed alerts with who reviewed them and when.
- **Feedback:** mark a detection correct or incorrect, or flag a missed issue with its defect,
  severity and region. Exported as CSV for a curated future training set, never added to training
  automatically.

**Model quality and operations**

- **Model Performance:** validation and locked-test metrics, calibration, and the published alert
  threshold (versioned: every result keeps the threshold version that produced it).
- **Status:** live GPUs and queue; speed, latency, throughput and queue wait over 24 hours,
  7 days or 30 days, per GPU type.
- **GPU workers anywhere:** Georgia Tech PACE, cloud or any 24 GB NVIDIA GPU, all claiming jobs
  from one shared queue with a lease; a crashed worker's job resumes from its last saved batch.
- **Scheduling:** shortest remaining work first, with aging so long matches never starve, and a
  long job can pause between batches for a short one.

**Accounts and security**

- Viewer, reviewer and admin roles; admins manage users. Every API route declares its role.
- Passwords are scrypt-hashed, sessions are HttpOnly cookies with CSRF protection, failed sign-ins
  are throttled, and media is private behind short-lived signed links.

**Measured results**

The model and its evaluation (frames split by game, so no game is in two sets):

| | Validation (4 training seeds) | Locked test (final model, run once) |
| --- | --- | --- |
| Data | 184 frames, 22 games | 186 frames, 24 games (train: 849 frames, 106 games) |
| Average precision (issue vs. no issue) | 0.894 ± 0.008 | **0.887** [0.794, 0.952] |
| At the default 0.5 threshold (what the app uses) | precision 0.80, recall 0.80 | **precision 0.80, recall 0.69** |
| At the precision-first threshold (0.66) | recall 0.651 at 90% precision | **precision 0.965, recall 0.585** |

Speed on one NVIDIA RTX 4090 (24 GB), December 8 code, default configuration; no L4 was available:

| Work per frame | Time (p95) |
| --- | --- |
| Check a frame (enough to flag it and raise alerts) | 0.13 s; 0.09 s average as the worker runs it, about 11 frames/s |
| Check and describe a flagged frame, batch 16 / 32 | 0.63 s / 0.45 s |
| Heat map, per flagged frame | 2.8 s |

End to end on real game video, one RTX 4090: a 3-hour game takes about 3 minutes when only checking
and about 13 minutes in the worst case, when 97.5% of frames are flagged and described (14.5 times
faster than real time). The client's budget is 5 seconds per frame. The full benchmark tables
are in the [detailed design](docs/DETAILED_DESIGN.md#7-performance).

### Bugs fixed during development

| Bug | Fix |
| --- | --- |
| A fresh clone could not build the frontend or import `streamsense.data`: the `.gitignore` rule `data/` also hid the source folders `frontend/src/data/`, `ml/streamsense/data/` and `ml/conf/data/`, so they were never committed | Folders restored and excepted in `.gitignore` (December 7) |
| CI failed on every push: `ml/` lint saw `streamsense.data` as an outside library because that folder was missing | Fixed by restoring the folder; CI green |
| On a shared host with 255 CPU cores, PyTorch and FFmpeg started one thread per core and starved the GPU: 2.3 frames/s | CPU threads capped (8 for PyTorch, 4 per video decoder): 12.9 frames/s |
| Flagged frames were scored twice, once by the worker and again before generating the explanation | The worker passes its score along: 687 to 596 ms per flagged frame |
| Batched explanation writing could hold back hours of checked frames on mostly clean footage, so the timeline stalled and a crash would lose them | At most one explanation batch of frames is ever held back; regression test added |
| Uploads over 2 GB failed: the upload size column was a 32-bit integer | Changed to a 64-bit integer, supporting 10 GB and larger videos |
| A single bad sample raised an alert | An alert needs at least 2 consecutive flagged samples; `recompute_alerts.py` re-applies the rule to stored results |
| Two waiting jobs of equal size could both pause for each other, found in a live two-GPU test | Scheduler fixes: only the job with the most work left pauses, never both |
| The Status page showed a GPU busy on a long job as offline | A job's progress now counts as the worker's heartbeat |
| Rolling PACE workers inherited the previous job's batch size | Each worker sizes its batch for its own GPU |
| The games list pulled every frame of every game from the database (most of the database traffic) | The list reads only flagged frames' summary fields |
| Production web builds called the API on another origin, so session cookies were not sent | Builds use the same-origin `/api` proxy |
| Results could be recorded without the `+merged` mark when the model had not loaded yet | The worker loads the model before recording the job's model version |

### Known bugs, limitations and missing features

| Item | Status |
| --- | --- |
| **No live-stream input.** StreamSense analyzes uploaded recordings and shows results while a job runs; it does not connect to a live camera feed (RTMP or HLS) | Not in this release |
| **Not measured on an NVIDIA L4**, the client's target GPU. Speed is measured on an RTX 4090, L40S and RTX PRO 6000 Blackwell | Missing measurement |
| **Heat maps are not validated** against labelled defect locations; they show where the model's evidence is | Open |
| **Severity is not validated per defect:** the labels rate the whole image | Shown as such in the app |
| **Naming the specific defect is weak** (class F1 about 0.37); stitching and miscalibration are rare in the data | Needs more labelled data |
| The app alerts at the default 0.5 threshold (precision 0.80). The precision-first threshold (precision 0.965) must be published by an admin on the Model Performance page | Configuration choice |
| Feedback can queue a fine-tune request, but training on it is a manual, curated step | By design |
| No single sign-on (OIDC); sign-in is email and password | Not in this release |
| No database migrations (Alembic); new nullable columns are added at startup | Not in this release |
| The backend test suite runs on SQLite; Postgres is used in production but not tested in CI | Open |
| No automatic deploys: the web app (Vercel) and API (AWS) are deployed by hand, and no Dockerfiles or Terraform | Not in this release |
| No automated database backups | Not in this release |
| The scoring pass and explanation writing each process a flagged frame's prompt and image; reusing the first pass's cache could save an estimated 20 to 25% on heavily flagged footage | Planned improvement |

## What is in this repository

| Folder | What it is |
| --- | --- |
| [`ml/`](ml/README.md) | Model research and training: data audit, locked game-level split, baselines, VLM fine-tuning with LoRA, evaluation, experiment log |
| [`backend/`](backend/README.md) | The service: FastAPI app, GPU worker, database, S3 media, accounts and roles, deploy scripts |
| [`frontend/`](frontend/README.md) | The review web app (React and TypeScript) |
| [`docs/`](docs/README.md) | The detailed design (as built), plus the October planning documents |

## Data and privacy

Client footage, labels, predictions and trained checkpoints are **not** in this repository: they
stay on private storage (PACE scratch, a private S3 bucket). Everything here is code,
configuration, tests on synthetic data, and aggregate evaluation results. See
[AGENTS.md](AGENTS.md) for how work in this repository is done.
