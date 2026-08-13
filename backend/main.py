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
from backend.routers import accuracy, fields, jobs, purchase_orders, results, upload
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
app.include_router(purchase_orders.router)


@app.get("/", response_class=HTMLResponse)
async def page_dashboard(request: Request):
    return templates.TemplateResponse(request, "dashboard.html", {"active_nav": "dashboard"})


@app.get("/upload", response_class=HTMLResponse)
async def page_upload(request: Request):
    return templates.TemplateResponse(request, "upload.html", {"active_step": 1, "active_nav": "upload"})


@app.get("/select-fields", response_class=HTMLResponse)
async def page_select_fields(request: Request):
    return templates.TemplateResponse(request, "select_fields.html", {"active_step": 2, "active_nav": "upload"})


@app.get("/processing", response_class=HTMLResponse)
async def page_processing(request: Request):
    return templates.TemplateResponse(request, "processing.html", {"active_step": 3, "active_nav": "upload"})


@app.get("/results", response_class=HTMLResponse)
async def page_results(request: Request):
    tier = request.query_params.get("tier")
    active_nav = f"results_{tier}" if tier else "results"
    return templates.TemplateResponse(request, "results.html", {"active_step": 4, "active_nav": active_nav})


@app.get("/review/{document_id}", response_class=HTMLResponse)
async def page_review(request: Request, document_id: str):
    return templates.TemplateResponse(request, "review.html", {"active_step": 4, "active_nav": "results"})


@app.get("/purchase-orders", response_class=HTMLResponse)
async def page_purchase_orders(request: Request):
    return templates.TemplateResponse(request, "purchase_orders.html", {"active_nav": "purchase_orders"})


@app.get("/purchase-orders/{po_id}", response_class=HTMLResponse)
async def page_purchase_order_detail(request: Request, po_id: str):
    return templates.TemplateResponse(request, "purchase_order_detail.html", {"active_nav": "purchase_orders"})


@app.get("/health")
async def health():
    return {"status": "ok"}
