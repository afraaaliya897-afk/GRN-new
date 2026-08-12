# Limitations

Honest documentation of what this system doesn't do well, what the confidence score does and
doesn't mean, and what would need to change to grow past its current scale. Read this before
trusting the system further than it's designed for.

## Known weak points

- **Handwritten serial numbers remain the hardest field.** The hedge-language override
  (`backend/services/confidence.py`) catches cases where the model *says* it's unsure, but a
  confidently wrong digit (e.g. reading a handwritten "8" as "3") will not be caught by anything
  in this system. Confidence scoring cannot detect a wrong-but-fluent answer — only accuracy
  validation against ground truth (the accuracy log) can.
- **Only the first page of a multi-page PDF is processed.** GRNs in this workflow are assumed to
  be single-page delivery notes; a PDF with continuation pages (e.g. a long items table spilling
  onto page 2) will silently lose everything after page 1. If multi-page GRNs turn out to be
  common, `backend/services/preprocessing.py:load_first_page_as_image` needs to become
  multi-page-aware and the extraction/merge logic in `pipeline.py` needs to handle combining
  fields across pages.
- **Arabic + English mixed letterhead** is read by the vision model as-is; there's no
  vendor-name normalization step (e.g. mapping "Proscape" vs "PROSCAPE LLC" vs an Arabic
  rendering of the same vendor to one canonical value). Expect some vendor-name variance in
  exports until/unless a normalization step is added.
- **No image dedup / duplicate-upload detection.** Re-uploading the same file twice creates two
  separate `Document` rows and spends API cost twice.
- **No fallback if a vision provider is down or misconfigured** beyond the single rate-limit
  retry — a genuine provider outage surfaces as a failed document, not an automatic switch to
  the other backend.

## What the confidence score does and doesn't guarantee

`backend/services/confidence.py` computes a **heuristic** 0.0-1.0 score from three signals: how
many requested fields came back non-null, how substantial the model's raw transcription is, and
an image-quality score (blur + resolution) from preprocessing. This is explicitly **not** a
calibrated statistical probability — neither GPT-4o nor Claude expose a native per-field
confidence value, so nothing here has been validated against a large labeled dataset.

What it's useful for: a **relative** signal for triage (route the sketchier documents to a
human, let the clean ones through) and a way to catch obviously incomplete extractions.

What it's *not* useful for: as a stand-alone guarantee that a document's data is correct. A
document can score 95% and still contain a wrong value the model read fluently but incorrectly.
The only way to know real accuracy is the accuracy validation mode
(`data/accuracy_log.jsonl` + `scripts/summarize_accuracy.py`) — treat that measured number, not
the per-document heuristic score, as the trustworthy accuracy figure over time.

## Concurrency & scale

This system is built and tuned for **2-3 concurrent users**, per the spec. Specifically:

- The fair per-session queue (`queue_manager.py`) and the rate limiter (`slowapi`, in-memory
  storage) both keep their state **inside a single Python process**. The Docker image
  deliberately runs Gunicorn with **one** worker (`-w 1`) for this reason — concurrency comes
  from asyncio handling many requests on one event loop, not from multiple OS processes. Scaling
  to multiple worker processes or multiple machines would require moving that state to a shared
  store (e.g. Redis-backed rate limiting via `slowapi`'s Redis storage, and a real task
  queue/broker instead of the in-memory `FairQueueManager`) — otherwise each process would
  enforce fairness and rate limits independently and the guarantees the spec asks for would
  silently break.
- SQLite is a single-writer database. Fine at this scale (writes are small and infrequent
  relative to the 8-15s model calls that dominate wall-clock time), but it is not the right
  choice if this grows to dozens of concurrent users — see the spec's own guidance not to
  over-engineer this prematurely.
- Uploaded files live on local disk (`storage/uploads/`). Running more than one app instance (or
  redeploying to a different host) would need shared/object storage (e.g. Azure Blob, as the
  spec anticipates) instead of a local volume.
- The Docker build/compose files were written to spec but **not verified locally** — the
  environment this was built in has no Docker Desktop installed. Please run
  `docker compose up --build` yourself before depending on it.

## Cost tracking accuracy

`backend/services/usage_cost.py` estimates $/document from a small hardcoded pricing table, not
a live pricing API. Treat `estimated_cost_usd` in the usage log as directional ("are we roughly
on budget"), not as an exact invoice reconciliation figure — check it against your actual
OpenAI/Anthropic billing periodically and update the pricing table if it drifts.

## No authentication

Per the spec, this build intentionally has no login system — it's a shared-access internal
tool. The anonymous session cookie (`grn_session`) exists only to make concurrency fairness and
rate limiting per-"user" possible; it is **not** an identity or security boundary. Anyone with
network access to the deployed app can use it and see all results. If this needs to be exposed
beyond a trusted internal network, add real authentication first — the session-id seam
(`backend/services/session.py`) was built so that swap can happen without touching
`queue_manager.py` or the rate limiter.
