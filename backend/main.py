import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware

from backend.config import get_settings
from backend.database import init_db
from backend.routers import accuracy, fields, jobs, results, upload
from backend.services.cleanup import run_cleanup_loop
from backend.services.queue_manager import init_queue_manager, shutdown_queue_manager
from backend.services.rate_limit import limiter

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

BASE_DIR = Path(__file__).resolve().parent
settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    init_queue_manager(settings.max_concurrent_extractions, settings.max_concurrent_per_session)
    cleanup_task = asyncio.create_task(run_cleanup_loop(settings.file_retention_days))
    yield
    cleanup_task.cancel()
    await shutdown_queue_manager()


app = FastAPI(title="GRN Intelligent Document Processing", lifespan=lifespan)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(SlowAPIMiddleware)

app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

app.include_router(upload.router)
app.include_router(jobs.router)
app.include_router(results.router)
app.include_router(accuracy.router)
app.include_router(fields.router)


@app.get("/", response_class=HTMLResponse)
async def page_dashboard(request: Request):
    return templates.TemplateResponse(request, "dashboard.html", {})


@app.get("/review/{document_id}", response_class=HTMLResponse)
async def page_review(request: Request, document_id: str):
    folder = request.query_params.get("folder", "inbox")
    return templates.TemplateResponse(request, "review.html", {"folder": folder})


@app.get("/health")
async def health():
    return {"status": "ok"}
