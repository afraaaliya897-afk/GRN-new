from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel

ModelChoice = Literal["gpt-4o", "claude"]


class FieldDefinition(BaseModel):
    key: str
    label: str
    scope: Literal["header", "line_item"] = "header"
    default_enabled: bool = True


class UploadedFileOut(BaseModel):
    id: str
    filename: str
    file_size: int
    status: str


class UploadBatchOut(BaseModel):
    batch_id: str
    files: list[UploadedFileOut]
    rejected: list[dict] = []  # [{filename, reason}] for files that failed server-side validation


class ExtractRequest(BaseModel):
    batch_id: str
    fields: list[str]
    model: ModelChoice = "gpt-4o"
    threshold: int = 90


class ExtractResponse(BaseModel):
    batch_id: str
    document_ids: list[str]


class DocumentStatusOut(BaseModel):
    id: str
    filename: str
    vendor_guess: str | None = None
    status: str
    confidence_score: float | None = None
    tier: str | None = None
    error_message: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    elapsed_seconds: float | None = None


class JobsPollResponse(BaseModel):
    batch_id: str
    documents: list[DocumentStatusOut]
    all_done: bool


class ResultOut(BaseModel):
    id: str
    filename: str
    model_used: str
    status: str
    header: dict[str, Any]
    line_items: list[dict[str, Any]]
    confidence_score: float | None = None
    tier: str | None = None
    serial_hedge_detected: bool = False
    created_at: datetime


class ResultsSummary(BaseModel):
    auto_approved: int
    needs_review: int
    manual_entry: int
    total: int


class ResultsResponse(BaseModel):
    threshold: int
    summary: ResultsSummary
    documents: list[ResultOut]


class DashboardDocumentOut(BaseModel):
    """Superset used by the sidebar-folder document grid — covers both in-progress (Inbox)
    and completed/failed documents so the whole dashboard can be driven by one endpoint."""

    id: str
    filename: str
    model_used: str
    status: str
    vendor_guess: str | None = None
    header: dict[str, Any]
    line_items: list[dict[str, Any]]
    confidence_score: float | None = None
    tier: str | None = None
    serial_hedge_detected: bool = False
    error_message: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    elapsed_seconds: float | None = None


class QueueCounts(BaseModel):
    inbox: int
    auto_approved: int
    needs_review: int
    manual_entry: int
    error: int


class DocumentDetailOut(BaseModel):
    id: str
    filename: str
    model_used: str
    status: str
    requested_fields: list[str]
    extracted_fields: dict[str, Any] | None
    corrected_fields: dict[str, Any] | None
    raw_text_transcription: str | None
    confidence_score: float | None
    confidence_breakdown: dict[str, Any] | None
    serial_hedge_detected: bool
    tier: str | None
    error_message: str | None


class CorrectionRequest(BaseModel):
    corrected_fields: dict[str, Any]


class AccuracyFieldResult(BaseModel):
    field: str
    line_item_index: int | None = None  # None = header field; otherwise index into line_items
    extracted_value: Any = None
    is_correct: bool
    corrected_value: Any = None


class AccuracyLogRequest(BaseModel):
    document_id: str
    results: list[AccuracyFieldResult]
