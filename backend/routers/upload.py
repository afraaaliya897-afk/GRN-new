import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, Request, Response, UploadFile
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.database import get_db_session
from backend.models import Document
from backend.schemas import UploadBatchOut, UploadedFileOut
from backend.services.rate_limit import limiter
from backend.services.session import get_or_create_session_id

router = APIRouter(prefix="/api", tags=["upload"])

ALLOWED_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png"}
ALLOWED_CONTENT_TYPES = {"application/pdf", "image/jpeg", "image/png", "image/jpg"}

settings = get_settings()


@router.post("/upload", response_model=UploadBatchOut)
@limiter.limit(settings.upload_rate_limit)
async def upload_files(
    request: Request,
    response: Response,
    files: list[UploadFile],
    db: Session = Depends(get_db_session),
    session_id: str = Depends(get_or_create_session_id),
) -> UploadBatchOut:
    """Accepts a multi-file batch (spec: 2-10 files), validates size/type SERVER-SIDE (not
    just in the browser), and stores accepted files immediately. Field selection and the
    actual extraction happen later via POST /api/extract — this endpoint only has to be fast
    (disk I/O), it never calls a vision model.
    """
    batch_id = uuid.uuid4().hex
    accepted: list[UploadedFileOut] = []
    rejected: list[dict] = []

    for upload in files:
        ext = Path(upload.filename or "").suffix.lower()
        content_type = upload.content_type or ""

        if ext not in ALLOWED_EXTENSIONS and content_type not in ALLOWED_CONTENT_TYPES:
            rejected.append({"filename": upload.filename, "reason": "Unsupported file type — only PDF, JPG, PNG are accepted."})
            continue

        file_bytes = await upload.read()
        if len(file_bytes) > settings.max_upload_bytes:
            rejected.append(
                {
                    "filename": upload.filename,
                    "reason": f"File exceeds the {settings.max_upload_mb}MB limit ({len(file_bytes) / (1024*1024):.1f}MB).",
                }
            )
            continue
        if len(file_bytes) == 0:
            rejected.append({"filename": upload.filename, "reason": "File is empty."})
            continue

        doc_id = uuid.uuid4().hex
        stored_path = settings.upload_dir_path / f"{doc_id}{ext}"
        stored_path.write_bytes(file_bytes)

        doc = Document(
            id=doc_id,
            batch_id=batch_id,
            session_id=session_id,
            filename=upload.filename or f"{doc_id}{ext}",
            stored_path=str(stored_path),
            file_size=len(file_bytes),
            content_type=content_type or "application/octet-stream",
            requested_fields=[],
            status="uploaded",
        )
        db.add(doc)
        accepted.append(UploadedFileOut(id=doc.id, filename=doc.filename, file_size=doc.file_size, status=doc.status))

    db.commit()

    return UploadBatchOut(batch_id=batch_id, files=accepted, rejected=rejected)
