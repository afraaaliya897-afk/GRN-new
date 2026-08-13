from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.database import get_db_session
from backend.models import PurchaseOrder
from backend.schemas import PurchaseOrderCreate, PurchaseOrderOut, PurchaseOrderUpdate

router = APIRouter(prefix="/api/purchase-orders", tags=["purchase_orders"])


@router.get("", response_model=list[PurchaseOrderOut])
async def list_purchase_orders(db: Session = Depends(get_db_session)) -> list[PurchaseOrderOut]:
    stmt = select(PurchaseOrder).order_by(PurchaseOrder.created_at.desc())
    return list(db.scalars(stmt))


@router.post("", response_model=PurchaseOrderOut)
async def create_purchase_order(body: PurchaseOrderCreate, db: Session = Depends(get_db_session)) -> PurchaseOrderOut:
    po = PurchaseOrder(po_number=body.po_number, vendor=body.vendor, date=body.date, line_items=[])
    db.add(po)
    db.commit()
    return po


@router.get("/{po_id}", response_model=PurchaseOrderOut)
async def get_purchase_order(po_id: str, db: Session = Depends(get_db_session)) -> PurchaseOrderOut:
    po = db.get(PurchaseOrder, po_id)
    if po is None:
        raise HTTPException(404, "Purchase order not found.")
    return po


@router.patch("/{po_id}", response_model=PurchaseOrderOut)
async def update_purchase_order(po_id: str, body: PurchaseOrderUpdate, db: Session = Depends(get_db_session)) -> PurchaseOrderOut:
    po = db.get(PurchaseOrder, po_id)
    if po is None:
        raise HTTPException(404, "Purchase order not found.")
    if body.vendor is not None:
        po.vendor = body.vendor
    if body.date is not None:
        po.date = body.date
    if body.status is not None:
        po.status = body.status
    if body.line_items is not None:
        po.line_items = body.line_items
    db.commit()
    return po


@router.delete("/{po_id}", status_code=204)
async def delete_purchase_order(po_id: str, db: Session = Depends(get_db_session)) -> Response:
    """Existing documents keep whatever matching_result they already have — matching is
    re-derived on-demand (Run/Re-run Matching), never automatically, so a stale reference to a
    deleted PO just surfaces as 'no purchase order found' on next match rather than corrupting
    anything (see review.js:renderMatchingSection).
    """
    po = db.get(PurchaseOrder, po_id)
    if po is None:
        raise HTTPException(404, "Purchase order not found.")
    db.delete(po)
    db.commit()
    return Response(status_code=204)
