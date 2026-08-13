import json
from pathlib import Path

from fastapi import APIRouter

from backend.config import get_settings
from backend.schemas import FieldDefinition

router = APIRouter(prefix="/api", tags=["fields"])
settings = get_settings()

FIELDS_CONFIG_PATH = Path(__file__).resolve().parent.parent / "fields_config.json"


@router.get("/fields", response_model=list[FieldDefinition])
async def list_fields() -> list[FieldDefinition]:
    """Extractable fields come from a config file, not hardcoded checkboxes — add a vendor's
    new field to backend/fields_config.json and it shows up on Screen 2 with no code change.
    """
    raw = json.loads(FIELDS_CONFIG_PATH.read_text())
    return [FieldDefinition(**item) for item in raw]


@router.get("/settings")
async def get_ui_settings() -> dict:
    return {
        "default_auto_approve_threshold": settings.default_auto_approve_threshold,
        "review_band_width": settings.review_band_width,
        "max_upload_mb": settings.max_upload_mb,
        "idp_available": bool(settings.azure_document_intelligence_endpoint and settings.azure_document_intelligence_key),
    }
