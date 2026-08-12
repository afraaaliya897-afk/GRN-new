FROM python:3.12-slim

# libgl1/libglib2.0-0 are OpenCV's runtime dependencies (libGL, glib) that opencv-python-headless
# still needs on Debian slim images even though the "headless" build drops the GUI bindings.
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1 \
    libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend ./backend
COPY scripts ./scripts

RUN mkdir -p storage/uploads data

EXPOSE 8000

# Gunicorn + a Uvicorn worker class, NOT the `uvicorn --reload` dev server — that part follows
# spec section 6 directly. But note this deliberately runs -w 1 (one worker process), not -w 4:
# the fair per-session queue (queue_manager.py) and the rate limiter both keep their state
# in-memory inside a single process. Concurrency for 2-3 simultaneous users comes from asyncio
# handling many requests at once on ONE event loop — not from multiple OS processes — which is
# exactly the "FastAPI + async" alternative the spec offers instead of multi-worker Gunicorn.
# Running -w 4 here would silently break fairness/rate-limiting by splitting that shared state
# across 4 uncoordinated processes with no shared store between them. See LIMITATIONS.md for
# what changes (a shared store like Redis) if this ever needs to scale past one process.
CMD ["gunicorn", "backend.main:app", "-k", "uvicorn.workers.UvicornWorker", "-w", "1", "--bind", "0.0.0.0:8000", "--timeout", "120"]
