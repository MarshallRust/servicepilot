"""
Invoices.

  - The service desk sees every invoice in the organization. A contractor sees the ones they made
  - Anyone can make one. A contractor can only link one to a job they're assigned to
  - The server works out every line amount and the total itself. Whatever totals the browser
    sends get ignored, so nobody can send a $5 total on a $500 job
"""
import json
import threading
from datetime import timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from db import Invoice, User, WorkOrder, get_db, now
from security import current_user, log, service_desk
from .common import Body, clean, ms
from .work_orders import DATE, get_wo, is_assigned

router = APIRouter(prefix="/api")


class LaborIn(Body):
    desc: str = Field(min_length=1, max_length=2000)
    hours: float = Field(ge=0, le=10000)
    rate: float = Field(ge=0, le=100000)


class ItemIn(Body):
    desc: str = Field("", max_length=200)
    qty: float = Field(ge=0, le=100000)
    cost: float = Field(ge=0, le=1_000_000)
    type: Literal["Part", "Labor", "Labor billed to tenant"] = "Part"


class InvoiceIn(Body):
    workOrderId: int | None = None
    custName: str = Field("", max_length=120)
    custEmail: str = Field("", max_length=254)
    jobAddress: str = Field("", max_length=250)
    woDate: str = Field("", pattern=DATE)
    dueDate: str = Field("", pattern=DATE)
    notes: str = Field("", max_length=2000)
    labor: LaborIn
    items: list[ItemIn] = Field(default_factory=list, max_length=100)


def _money(x):
    return round(x + 1e-9, 2)


def _build(body: InvoiceIn):
    labor = {"desc": clean(body.labor.desc), "hours": body.labor.hours, "rate": body.labor.rate,
             "amount": _money(body.labor.hours * body.labor.rate)}
    items = [{"desc": clean(i.desc), "qty": i.qty, "cost": i.cost, "type": i.type, "amount": _money(i.qty * i.cost)}
             for i in body.items]
    data = {"custName": clean(body.custName), "custEmail": clean(body.custEmail), "jobAddress": clean(body.jobAddress),
            "woDate": body.woDate, "dueDate": body.dueDate, "notes": clean(body.notes), "labor": labor, "items": items}
    return data, _money(labor["amount"] + sum(i["amount"] for i in items))


def inv_dict(inv, wo_nums):
    d = json.loads(inv.data)
    d.update({"id": inv.id, "num": inv.num, "workOrderId": inv.work_order_id,
              "workOrderNum": wo_nums.get(inv.work_order_id), "total": inv.total,
              "created": ms(inv.created_at), "createdBy": inv.created_by})
    return d


def _wo_nums(db, org_id):
    return dict(db.execute(select(WorkOrder.id, WorkOrder.num).where(WorkOrder.org_id == org_id)).all())


def _check_link(db, wo_id, me):
    if wo_id is None:
        return None
    w = get_wo(db, wo_id, me)
    if me.role == "contractor" and not is_assigned(w, me):
        raise HTTPException(403, "You can only bill jobs you're assigned to")
    return w.id


def _visible(db, me):
    q = select(Invoice).where(Invoice.org_id == me.org_id)
    if me.role == "contractor":
        q = q.where(Invoice.created_by == me.id)
    return q


@router.get("/invoices")
def list_invoices(me: User = Depends(current_user), db: Session = Depends(get_db)):
    nums = _wo_nums(db, me.org_id)
    return [inv_dict(i, nums) for i in db.scalars(_visible(db, me).order_by(Invoice.created_at.desc())).all()]


_number_lock = threading.Lock()


def _insert(db, org_id, user_id, wo_id, data, total, created_at=None):
    """Next invoice number for the organization, starting at 101 like before. The lock stops two
    requests at the same moment from grabbing the same number. There's only one server process,
    so that's enough, and the unique constraint is there in case that ever changes."""
    with _number_lock:
        top = db.scalar(select(func.max(Invoice.num)).where(Invoice.org_id == org_id)) or 100
        inv = Invoice(org_id=org_id, num=top + 1, work_order_id=wo_id, data=json.dumps(data), total=total,
                      created_by=user_id, created_at=created_at or now())
        db.add(inv)
        try:
            db.flush()
        except IntegrityError:
            raise HTTPException(409, "Couldn't get an invoice number, try again")
    return inv


@router.post("/invoices")
def create_invoice(body: InvoiceIn, me: User = Depends(current_user), db: Session = Depends(get_db)):
    wo_id = _check_link(db, body.workOrderId, me)
    data, total = _build(body)
    inv = _insert(db, me.org_id, me.id, wo_id, data, total)
    db.commit()
    return inv_dict(inv, _wo_nums(db, me.org_id))


@router.put("/invoices/{inv_id}")
def update_invoice(inv_id: int, body: InvoiceIn, me: User = Depends(current_user), db: Session = Depends(get_db)):
    inv = db.scalar(_visible(db, me).where(Invoice.id == inv_id))
    if not inv:
        raise HTTPException(404, "That invoice doesn't exist")
    inv.work_order_id = _check_link(db, body.workOrderId, me)
    data, inv.total = _build(body)
    inv.data = json.dumps(data)
    inv.updated_at = now()
    db.commit()
    return inv_dict(inv, _wo_nums(db, me.org_id))


# ---------- Bringing over what was saved in the browser before accounts ----------

class LegacyWorkOrder(Body):
    id: str = Field(max_length=60)
    num: str = Field("", max_length=40)
    company: str = Field("", max_length=100)
    customer: str = Field("", max_length=120)
    phone: str = Field("", max_length=40)
    address: str = Field("", max_length=250)
    description: str = Field("", max_length=5000)
    priority: str = Field("normal", max_length=10)
    status: str = Field("new", max_length=12)
    appointmentDate: str = Field("", pattern=DATE)
    created: float | None = None


class LegacyInvoice(InvoiceIn):
    model_config = {"extra": "ignore"}      # old ones have id, num, total etc. The server works those out again
    workOrderId: str | None = Field(None, max_length=60)
    created: float | None = None


class ImportIn(Body):
    workOrders: list[LegacyWorkOrder] = Field(default_factory=list, max_length=5000)
    invoices: list[LegacyInvoice] = Field(default_factory=list, max_length=5000)


def _when(created_ms):
    from datetime import datetime
    try:
        return datetime.fromtimestamp(created_ms / 1000, timezone.utc).replace(tzinfo=None) if created_ms else now()
    except (OverflowError, OSError, ValueError):
        return now()


@router.post("/import")
def import_local(body: ImportIn, me: User = Depends(service_desk), db: Session = Depends(get_db)):
    """Copies the work orders and invoices from one browser's localStorage into the organization."""
    from db import Seen, WorkOrder as WO
    id_map = {}
    for old in body.workOrders:
        w = WO(org_id=me.org_id, num=clean(old.num) or "WO-0000", company=clean(old.company),
               customer=clean(old.customer) or "Unnamed customer", phone=clean(old.phone), address=clean(old.address),
               description=clean(old.description),
               priority=old.priority if old.priority in ("low", "normal", "high", "urgent") else "normal",
               status=old.status if old.status in ("new", "scheduled", "progress", "done") else "new",
               appointment_date=old.appointmentDate, source="import", created_by=me.id, created_at=_when(old.created))
        db.add(w)
        db.flush()
        db.add(Seen(work_order_id=w.id, user_id=me.id))
        id_map[old.id] = w.id
    for old in body.invoices:
        data, total = _build(old)
        _insert(db, me.org_id, me.id, id_map.get(old.workOrderId), data, total, _when(old.created))
    db.commit()
    log.info("import org=%s by=%s work_orders=%s invoices=%s", me.org_id, me.id, len(body.workOrders), len(body.invoices))
    return {"workOrders": len(body.workOrders), "invoices": len(body.invoices)}
