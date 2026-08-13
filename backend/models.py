import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database import Base


def _uuid() -> str:
    return uuid.uuid4().hex


def _now() -> datetime:
    # Naive UTC, deliberately not tz-aware: SQLite doesn't preserve tzinfo across a round
    # trip (it comes back naive regardless of how the column is declared), so mixing aware
    # `datetime.now(timezone.utc)` writes with naive reads raises "can't subtract
    # offset-naive and offset-aware datetimes". Every datetime in this app is UTC by
    # convention instead — see the same pattern in jobs.py, pipeline.py, cleanup.py.
    return datetime.utcnow()


class Document(Base):
    """One uploaded file and everything learned about it.

    `extracted_fields` / `corrected_fields` both hold the shape {"header": {...},
    "line_items": [{...}, ...]} — real GRNs are a document-level header plus a variable-length
    items table, not a flat set of single values (see services/extractors/base.py).

    Note on tiers: Auto-Approve / Needs Review / Manual Entry is intentionally NOT a column
    here. It's derived at read time from confidence_score + a threshold, so moving the
    threshold slider on the Results screen re-buckets instantly without re-running extraction
    (see backend/services/confidence.py:tier_for and the acceptance criteria in the spec).
    """

    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    batch_id: Mapped[str] = mapped_column(String(32), index=True)
    session_id: Mapped[str] = mapped_column(String(64), index=True)

    filename: Mapped[str] = mapped_column(String(512))
    stored_path: Mapped[str] = mapped_column(String(1024))
    file_size: Mapped[int] = mapped_column(Integer)
    content_type: Mapped[str] = mapped_column(String(128))
    # Set by the retention cleanup job once the raw file is deleted from disk (spec section 8) —
    # the row and its extracted_fields/results are kept; only the original scan is removed.
    file_deleted: Mapped[bool] = mapped_column(Boolean, default=False)

    requested_fields: Mapped[list] = mapped_column(JSON, default=list)
    model_used: Mapped[str] = mapped_column(String(32), default="gpt-4o")
    threshold_at_submit: Mapped[int] = mapped_column(Integer, default=90)
    # Opt-in per batch (Screen 2 toggle) — see services/idp.py. Purely a supplementary
    # confidence signal; never used for actual field extraction.
    idp_used: Mapped[bool] = mapped_column(Boolean, default=False)

    status: Mapped[str] = mapped_column(String(16), default="uploaded", index=True)
    # uploaded (screen 1 done) -> queued (extract requested) -> processing -> (retrying ->)? complete | failed
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    vendor_guess: Mapped[str | None] = mapped_column(String(256), nullable=True)
    extracted_fields: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    corrected_fields: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    raw_text_transcription: Mapped[str | None] = mapped_column(Text, nullable=True)

    confidence_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence_breakdown: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    image_quality_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Forces Manual Entry regardless of numeric confidence — see spec section 4:
    # hedging language ("unclear"/"possibly"/"illegible") on the serial number field
    # must never be silently auto-approved.
    serial_hedge_detected: Mapped[bool] = mapped_column(Boolean, default=False)

    # Stage 2 — PO line-item matching (on-demand, triggered from the review screen, never
    # automatic — see services/matching.py). Kept separate from extracted_fields/
    # corrected_fields so a re-match can never corrupt the extraction/correction audit trail
    # those two columns exist to preserve. Linked to a PurchaseOrder via the header's
    # lpo_number field at match time, not a stored foreign key — a document can be re-linked
    # to a different PO without a migration.
    matching_status: Mapped[str] = mapped_column(String(16), default="not_started")
    matching_result: Mapped[list | None] = mapped_column(JSON, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    elapsed_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)

    usage_logs: Mapped[list["ApiUsageLog"]] = relationship(back_populates="document", cascade="all, delete-orphan")

    def header_value(self, key: str):
        """Corrected (human-reviewed) header value wins over the model's original extraction."""
        corrected_header = (self.corrected_fields or {}).get("header") or {}
        if key in corrected_header:
            return corrected_header[key]
        extracted_header = (self.extracted_fields or {}).get("header") or {}
        return extracted_header.get(key)

    def line_items(self) -> list[dict]:
        """Corrected line items replace the whole table (reviewers edit/save the full grid at
        once, not cell-by-cell) — falls back to the model's original rows if uncorrected."""
        corrected = self.corrected_fields or {}
        if "line_items" in corrected:
            return corrected["line_items"] or []
        extracted = self.extracted_fields or {}
        return extracted.get("line_items") or []


class ApiUsageLog(Base):
    """One row per extraction call, so spend can be monitored against the ~$0.01-0.03/doc estimate."""

    __tablename__ = "api_usage_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id: Mapped[str] = mapped_column(String(32), ForeignKey("documents.id"))
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(64))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    estimated_cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    document: Mapped[Document] = relationship(back_populates="usage_logs")


class PurchaseOrder(Base):
    """Reference data GRN line items are matched against (Stage 2). Line items are a JSON
    blob, same pattern as Document.line_items — a PO here is simple reference data, not
    something with its own extraction/confidence lifecycle, so a separate line-items table
    would be over-engineering for what's essentially a lookup list.
    """

    __tablename__ = "purchase_orders"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    po_number: Mapped[str] = mapped_column(String(128), index=True)
    vendor: Mapped[str] = mapped_column(String(256))
    date: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="open")
    line_items: Mapped[list] = mapped_column(JSON, default=list)  # [{item_id, item_description, quantity, unit}]
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class MatchMapping(Base):
    """A learned cache: once a human confirms 'this vendor's exact wording X means PO item Y',
    remember it — vendors reuse the same item descriptions across deliveries, so this lets a
    repeat description skip both the difflib shortlist and the LLM call entirely next time.
    Only ever written on explicit human confirmation (never on an unverified auto-match), so
    the cache can't compound a bad guess.
    """

    __tablename__ = "match_mappings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    vendor: Mapped[str] = mapped_column(String(256), index=True)
    raw_text: Mapped[str] = mapped_column(String(512), index=True)  # normalized (lowercased/stripped) line-item description
    po_number: Mapped[str] = mapped_column(String(128))
    po_item_id: Mapped[str] = mapped_column(String(128))
    po_item_description: Mapped[str] = mapped_column(String(512))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
