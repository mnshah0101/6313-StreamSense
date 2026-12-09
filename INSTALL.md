# StreamSense installation guide

Version 1.0 · December 8, 2026 · Release notes and features: [README.md](README.md)

This guide takes you from a fresh machine to a running StreamSense. Pick the setup you need:

| Setup | What you get | GPU needed |
| --- | --- | --- |
| [A. Local demo](#a-local-demo-no-gpu) | The full web app and API on one computer, with a stand-in model that flags dark, blown-out or blurry frames | No |
| [B. Real model on a GPU](#b-real-model-on-one-gpu-machine) | The trained StreamSense model analyzing your uploads | Yes, 24 GB |
| [C. Production deployment](#c-production-deployment) | Web app on Vercel, API on AWS, shared Postgres and S3, GPU workers anywhere | Yes, for workers |
| [D. Train and evaluate models](#d-train-and-evaluate-models) | The research pipeline that produced the model | Yes, 24 GB or more |

Setups B to D need the trained model run directory and, for D, the client's labelled frames.
Both are private client material: they are not in this repository and come from the project team
or the client's private storage.

## 1. Prerequisites

**Hardware**

- Any recent Linux or macOS computer for setup A (8 GB RAM, 5 GB free disk).
- For setups B to D: an NVIDIA GPU with at least **24 GB** of memory (the target is an
  [NVIDIA L4](https://www.nvidia.com/en-us/data-center/l4/); measured on L40S, RTX PRO 6000
  Blackwell and RTX 4090), a driver that supports CUDA 12.8 or newer, 32 GB RAM, and 40 GB free
  disk for the Python GPU environment and the base model download (about 9 GB).

**Software**

| Software | Version | Get it |
| --- | --- | --- |
| Git | any recent | [git-scm.com/downloads](https://git-scm.com/downloads) |
| Python | 3.11 (uv installs it for you) | [python.org/downloads](https://www.python.org/downloads/) |
| uv (Python package manager) | 0.13 or newer | [docs.astral.sh/uv/getting-started/installation](https://docs.astral.sh/uv/getting-started/installation/) |
| Node.js | 24 | [nodejs.org/en/download](https://nodejs.org/en/download) |
| NVIDIA driver (setups B to D) | CUDA 12.8 support | [nvidia.com/drivers](https://www.nvidia.com/en-us/drivers/) |

Install uv on Linux or macOS with `curl -LsSf https://astral.sh/uv/install.sh | sh`.

**Accounts (setup C only)**

- [AWS](https://aws.amazon.com/): an S3 bucket for media and an EC2 instance for the API.
- [Neon](https://neon.tech/) or any PostgreSQL 15+ database.
- [Vercel](https://vercel.com/) for the web app.
- Optional: Georgia Tech [PACE](https://pace.gatech.edu/) ICE access for GPU workers.

## 2. Download

```sh
git clone https://github.com/mnshah0101/6313-StreamSense.git
cd 6313-StreamSense
```

The repository holds three parts: `backend/` (API and GPU worker), `frontend/` (web app) and
`ml/` (model research and training).

## 3. Dependent libraries

All third-party libraries are pinned in lock files and installed by one command:

```sh
make setup
```

This runs `uv sync --locked --extra dev` in `backend/`, `uv sync --locked --only-group dev` in `ml/`
and `npm ci` in `frontend/`. The main libraries it installs:

- **Backend:** FastAPI, Uvicorn, SQLAlchemy, Pydantic, psycopg (Postgres), boto3 (S3), OpenCV and
  Pillow (video and images), scrypt password hashing via the standard library.
- **GPU extra** (setup B and C workers), installed with `cd backend && uv sync --locked --extra gpu`:
  PyTorch 2.10 (CUDA 12.8 build), Hugging Face Transformers 5.3, PEFT (LoRA), Accelerate, Hydra.
- **Frontend:** React 19, React Router 7, Vite 7, Tailwind CSS 4, TypeScript 5.9.
- **ML** (setup D): `cd ml && uv sync --locked --extra analysis --extra models --extra tracking`
  adds pandas, scikit-learn, PyTorch, Transformers, PEFT and MLflow.

## 4. Build

```sh
make verify    # backend tests and lint, ml lint, frontend type check and production build
```

A passing run ends with `✓ built` from the frontend. The production web app is built into
`frontend/dist/` by `npm --prefix frontend run build`; nothing else needs compiling.

## 5. Installation

**Directories.** Everything runs from the cloned folder. The API keeps its data in
`backend/var/` by default (set `STREAMSENSE_API_DATA_DIR` to move it):

```
backend/var/streamsense.db   SQLite database (local setups; Postgres in production)
backend/var/media/           uploaded videos, sampled frames, thumbnails, heat maps
```

For setups B and C, place the trained model run directory anywhere outside Git. It must contain:

```
<run_dir>/run_record.json         rebuilds the exact model, prompt and labels
<run_dir>/adapter/lora/           the LoRA weights (adapter_config.json, adapter_model.safetensors)
<run_dir>/adapter/vlm.json
```

**Configuration.** Copy the example settings and edit them:

```sh
cp backend/.env.example backend/.env
cp frontend/.env.example frontend/.env.local
```

Every backend setting takes the `STREAMSENSE_API_` prefix. The ones you are most likely to set:

| Setting | Meaning | Default |
| --- | --- | --- |
| `STREAMSENSE_API_BACKEND` | `dummy` (no GPU) or `streamsense` (the trained model) | `dummy` |
| `STREAMSENSE_API_RUN_DIR` | path to the model run directory | none |
| `STREAMSENSE_API_STREAMSENSE_REPO` | path to this repository's `ml/` folder | none |
| `STREAMSENSE_API_DATA_DIR` | where the database and local media live | `backend/var` |
| `STREAMSENSE_API_DB_URL` | Postgres URL (production); empty = SQLite in the data dir | empty |
| `STREAMSENSE_API_MEDIA_BACKEND` | `local` or `s3` | `local` |
| `STREAMSENSE_API_S3_BUCKET`, `_S3_PREFIX`, `_S3_REGION` | private media bucket | none, `streamsense/`, detected |
| `STREAMSENSE_API_EMBEDDED_WORKER` | run the worker inside the API process (dev only) | `true` |
| `STREAMSENSE_API_TORCH_THREADS` | CPU threads for PyTorch; keep 8 on large shared hosts | `8` |
| `STREAMSENSE_API_MERGE_LORA` | fold the LoRA into the base model (faster, tiny score change) | `false` |

AWS credentials come from the standard AWS chain: an instance role, or `AWS_ACCESS_KEY_ID` and
`AWS_SECRET_ACCESS_KEY` in `backend/.env`. Never commit `.env` files; they are git-ignored.

**First account.** StreamSense has no public sign-up. Create the first admin on the API host
(it prompts for a password of at least 10 characters), then add everyone else from Admin › Users:

```sh
cd backend
uv run python -m app.users create --email you@example.com --name "Your Name" --role admin
```

## 6. Run

### A. Local demo (no GPU)

```sh
cd backend
uv run python -m app.users create --email you@example.com --name You --role admin
uv run uvicorn app.main:app --port 8000          # API + built-in worker, stand-in model
```

In a second terminal:

```sh
cd frontend
cp .env.example .env.local     # contains VITE_API_URL=/api
STREAMSENSE_API_TARGET=http://127.0.0.1:8000 npm run dev
```

Open http://localhost:5173, sign in, click **New Analysis** and upload any MP4, MOV, JPG or PNG.
The timeline fills in as frames are analyzed. Results are tagged `dummy@0.1`.

### B. Real model on one GPU machine

```sh
cd backend
uv sync --locked --extra gpu
export STREAMSENSE_API_BACKEND=streamsense
export STREAMSENSE_API_RUN_DIR=/path/to/run_dir
export STREAMSENSE_API_STREAMSENSE_REPO=$PWD/../ml
export STREAMSENSE_API_EMBEDDED_WORKER=false
uv run uvicorn app.main:app --port 8000          # terminal 1: API
uv run python -m app.worker                      # terminal 2: GPU worker
```

The first start downloads the base model (Qwen3-VL-4B-Instruct, about 9 GB) from Hugging Face.
Set `HF_HOME` to a disk with room. Then run the web app as in setup A.

### C. Production deployment

1. **Database:** create a Postgres database and set `STREAMSENSE_API_DB_URL` (and
   `DATABASE_URL_UNPOOLED` for the deploy script) in `backend/.env`.
2. **Media:** create a private S3 bucket. Its CORS rule must allow `PUT` from each web app origin
   and expose the `ETag` header (browsers upload large files straight to S3 in parts).
3. **API on AWS:** with an AWS profile named `streamsense-deploy`,
   `python backend/scripts/aws_api.py up` creates the EC2 instance, IAM role, Elastic IP and HTTPS
   (Caddy on `<elastic-ip>.sslip.io`) and prints the API URL. Later updates:
   `python backend/scripts/aws_api.py update` (pulls `main` and restarts).
4. **Web app on Vercel:** set the `/api/:path*` rewrite in `frontend/vercel.json` to your API URL,
   then from `frontend/`: `npx vercel link` and `npx vercel deploy --prod`. Builds use
   `VITE_API_URL=/api`, so the browser talks to one origin and session cookies work.
5. **GPU workers** (any machine with a 24 GB NVIDIA GPU, same `backend/.env` for the database and
   S3, plus the model settings from setup B):
   - **Georgia Tech PACE:** `bash backend/scripts/pace_workers.sh start 1` keeps a rolling GPU
     worker queued; `bash backend/scripts/pace_up.sh` starts API + worker + web app for a
     self-contained demo on PACE (`pace_up.sh down` stops it).
   - **Any GPU server** (for example a cloud or Vast.ai instance): run
     `uv run python -m app.worker` from `backend/` under a process manager such as systemd or
     supervisor, with `STREAMSENSE_API_EMBEDDED_WORKER=false`. Workers claim jobs from the shared
     queue on their own; add as many as you like.
6. **Check it:** `curl https://<api-host>/health` returns `{"ok":true,…}`, and the Status page in
   the app lists each online GPU.

### D. Train and evaluate models

See [ml/README.md](ml/README.md). The short version, from `ml/` with the client data in `ml/data/`
and the locked split in `ml/splits/` (both private):

```sh
uv sync --locked --extra analysis --extra models --extra tracking
uv run python scripts/train.py +experiment=e00_smoke      # end-to-end smoke test, synthetic data
uv run python scripts/audit.py +experiment=e01_audit      # data audit and the locked game split
uv run python scripts/train.py +experiment=e07c_lora_explore model=qwen3_vl_4b   # the shipped model family
uv run pytest                                             # 170 tests
```

> **Note: `ml/splits/` is not in this repository.** The folder is git-ignored because the split
> files list client image keys, so a fresh clone has no `ml/splits/`. Nothing is lost: the split
> is deterministic. It is a seeded search (`split.seed: 42` in `ml/conf/split/game_level.yaml`)
> over the labels in the `stream_sense_files` data Vijay sent us earlier in the semester, so with
> that same data in `ml/data/`, the audit step above (`scripts/audit.py +experiment=e01_audit`)
> recreates `ml/splits/split_v1_seed42.json` and `ml/splits/LOCKED_TEST.json` with the same
> train/val/test games as ours. Different or modified data gives a different split.

## 7. Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| `uv: command not found`, or uv refuses `--locked` | uv missing or older than 0.13 | Install or update uv (section 1); run `uv self update` |
| Frontend build fails with "cannot find module ../data/types" | An old clone from before December 7, when `frontend/src/data/` was accidentally git-ignored | `git pull`; the folder is tracked now |
| `ModuleNotFoundError: streamsense.data`, or Hydra "Could not find 'data/taxonomy'" | Same cause for `ml/streamsense/data/` and `ml/conf/data/` | `git pull` |
| Analysis is very slow (about 1 frame per second) on a large server and the GPU sits idle | PyTorch starts one CPU thread per core; on shared hosts with hundreds of cores they fight | Keep `STREAMSENSE_API_TORCH_THREADS=8` (the default) and `STREAMSENSE_API_DECODE_THREADS=4` |
| `CUDA out of memory` in the worker log | GPU smaller than 24 GB, or another process on it | The worker halves its batch and continues; free the GPU or use a 24 GB card |
| Upload stops with a CORS or "ETag" error | S3 bucket CORS rule missing the web app origin or not exposing `ETag` | Add the origin with `PUT` allowed and `ETag` exposed |
| Sign-in works but every request returns 401 | The web app calls the API on another origin, so the session cookie is not sent | Use `VITE_API_URL=/api` with the Vite proxy (dev) or the Vercel rewrite (production) |
| `worker_gpu needs a Postgres STREAMSENSE_API_DB_URL` | PACE worker script started without a Postgres URL | Set `STREAMSENSE_API_DB_URL` in `backend/.env`; workers on two machines cannot share SQLite |
| API refuses to start: "Media dir … is under /tmp, which is not persistent" | `STREAMSENSE_API_DATA_DIR` points at `/tmp` or a node-local disk | Point it at persistent storage, or set `STREAMSENSE_API_ALLOW_EPHEMERAL_MEDIA=true` for a throwaway test |
| "Warning: unauthenticated requests to the HF Hub", slow first start | Hugging Face rate limit for anonymous downloads | Optional: set `HF_TOKEN`; the model downloads once into `HF_HOME` |
| Model refuses to load: "Saved adapter was trained on a different base model/revision" | Run directory and base model revision do not match | Use the run directory exactly as exported; do not edit `run_record.json` |
| `vercel deploy` fails: "The commit author doesn't have access to this team" | The latest commit's author email is not on your Vercel account | Add that email in Vercel › Account Settings › Emails, then deploy again |
| A job sits in "Queued" | No GPU worker is online | Start a worker (section 6 C.5); the Status page shows online GPUs |
