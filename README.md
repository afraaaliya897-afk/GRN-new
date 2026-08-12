# GRN Intelligent Document Processing

Upload scanned Goods Receipt Notes (GRNs) / delivery notes, pick which fields to extract, and
get back structured, confidence-routed results — using GPT-4o Vision or Claude Vision directly
on the document image (no OCR engine in the pipeline). Built for Tanseeq Investment LLC as a
precursor to a future D365 F&O / Power Automate integration.

See [LIMITATIONS.md](LIMITATIONS.md) for known weak points and what would need to change to
scale beyond a small internal team.

## How it works (3-screen flow)

1. **Upload** — drag/drop or browse a batch of 2-10 scanned PDFs/images.
2. **Select Fields** — choose which fields to extract, the vision model (GPT-4o or Claude), and
   the auto-approve confidence threshold.
3. **Processing** — a live queue shows each document's status and elapsed time as extraction
   runs in the background.
4. **Results** — a tabulated view with Auto-Approved / Needs Review / Manual Entry buckets,
   CSV export, and a click-to-edit detail view for correcting low-confidence extractions (which
   doubles as the accuracy-validation mode described below).

## Prerequisites

- Python 3.11+ (this project was built and tested against 3.12)
- An [OpenAI API key](https://platform.openai.com/api-keys) and/or an
  [Anthropic API key](https://console.anthropic.com/settings/keys) — you need at least one to
  extract anything, and both if you want to A/B compare the two backends on the same document.
- Docker + Docker Compose, only if you want the containerized deployment path.

## Local setup

```bash
# from the project root
python -m venv .venv
.venv\Scripts\activate        # Windows
# source .venv/bin/activate   # macOS/Linux

pip install -r requirements.txt

copy .env.example .env        # Windows
# cp .env.example .env        # macOS/Linux
```

Edit `.env` and fill in `OPENAI_API_KEY` and/or `ANTHROPIC_API_KEY`. Everything else has a
working default — see the comments in `.env.example` for what each setting controls
(auto-approve threshold, concurrency caps, rate limits, file retention, etc).

Run the dev server from the project root (so `.env` and the relative `storage/`/`data/` paths
resolve correctly):

```bash
uvicorn backend.main:app --reload
```

Open http://127.0.0.1:8000.

> **Windows note:** `uvicorn --reload` is what you want for local development. Don't run
> `gunicorn` directly on Windows — it depends on the POSIX `fcntl` module and won't start.
> Gunicorn is only used inside the Linux Docker image (see below).

## Running via Docker

```bash
docker compose up --build
```

This builds the image (Debian slim + the OpenCV runtime libraries it needs), starts the app on
`http://localhost:8000` under Gunicorn with a Uvicorn worker, and persists `storage/` and
`data/` in named volumes so uploads/results survive a rebuild. Make sure `.env` exists with your
API keys before running this — `docker compose` reads it via `env_file`.

> This repository includes the Dockerfile/docker-compose.yml as specified, but the Docker build
> itself was not run in the environment this project was built in (no Docker Desktop installed
> there). Please do a `docker compose up --build` smoke test on your side before relying on it.

## Accuracy validation mode

On the Results screen, click any row to open its detail view. Each field has an editable value
plus **✓ Correct / ✕ Incorrect** buttons. Marking a field logs that judgment (and any correction)
to `data/accuracy_log.jsonl` — one line per field, per review. Once you've accumulated some
reviews, summarize them with:

```bash
python scripts/summarize_accuracy.py
```

This prints measured accuracy % broken down by model, by vendor, and by model × field — real
evidence instead of guessing, and the basis for deciding things like "is Claude actually better
than GPT-4o at reading these handwritten serial numbers for Vendor X."

## Configuration reference

Every tunable knob lives in `.env` (see `.env.example` for the full list with inline
explanations): API keys and model ids, the default auto-approve threshold and review band,
concurrency caps (global and per-session), rate limits, file retention days, and the max upload
size. The list of extractable fields itself is config, not code — edit
`backend/fields_config.json` to add a field and it shows up on the Select Fields screen with no
code changes.

## Project layout

```
backend/
  main.py              FastAPI app, page routes, startup/shutdown hooks
  config.py            All settings (env-driven)
  models.py, database.py, schemas.py
  fields_config.json   Extractable field definitions
  routers/             upload, jobs (extract/poll), results, accuracy, fields
  services/
    preprocessing.py   PDF→image, denoise/CLAHE/upscale, image quality score
    extractors/        ExtractorInterface + OpenAI/Claude implementations
    confidence.py      Heuristic confidence scoring + tier routing
    pipeline.py         Per-document processing (preprocess → extract → score → persist)
    queue_manager.py    Fair, per-session round-robin scheduler with a global concurrency cap
    cleanup.py           Retention job — deletes old raw files, keeps extracted data
    rate_limit.py, session.py
  templates/, static/  Server-rendered UI (Jinja2 + vanilla JS, no build step)
scripts/summarize_accuracy.py
```

## Acceptance criteria checklist

See Section 12 of the original spec for the full list. In particular:
- Confidence scoring is designed to differentiate on scan quality (blur + resolution feed the
  heuristic directly) — a faded scan should score visibly lower than a crisp one.
- Switching the model toggle re-runs extraction under a new `model_used` value and stores an
  independent `Document` row, so GPT-4o and Claude results on the same file are both retrievable.
- The Results screen's threshold slider re-buckets tiers live from the stored `confidence_score`
  — it never re-triggers extraction.
- The retention cleanup job runs hourly in the background and removes files older than
  `FILE_RETENTION_DAYS` without manual intervention.
