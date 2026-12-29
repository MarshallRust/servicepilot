"""
Work orders. Like Jira issues in a project:

  - Everyone in the organization can see every work order
  - The service desk creates, edits, deletes and assigns them. A job can have any number of contractors
  - A contractor can only change the status of a job they're assigned to (start it, finish it).
    Everything else about the job is read only for them
  - The unseen dot is per person. Opening a job marks it seen for you, not for everyone
  - A work order filled in from a PDF comes with the readId of that read. Saving it records
    what the person kept and fixed, so the PDF reader can learn from it (reads.py)
"""
import re
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

import reads
from db import PRIORITIES, Assignment, Seen, User, WorkOrder, get_db, now
from security import current_user, log, service_desk
from .common import Body, clean, ms

router = APIRouter(prefix="/api/work-orders")

Status = Literal["new", "scheduled", "progress", "done"]
Priority = Literal["low", "normal", "high", "urgent"]
Source = Literal["manual", "catalyst", "keywords", "model", "import"]
DATE = r"^(\d{4}-\d{2}-\d{2})?$"
TIME = r"^(([01]\d|2[0-3]):[0-5]\d)?$"          # 24 hour HH:MM, or blank for no set time


class WorkOrderIn(Body):
    num: str = Field("", max_length=40)
    company: str = Field("", max_length=100)
    customer: str = Field(min_length=1, max_length=120)
    phone: str = Field("", max_length=40)
    address: str = Field("", max_length=250)
    description: str = Field("", max_length=5000)
    priority: Priority = "normal"
    status: Status = "new"
    appointmentDate: str = Field("", pattern=DATE)
    appointmentTime: str = Field("", pattern=TIME)
    source: Source = "manual"
    assigneeIds: list[int] = Field(default_factory=list, max_length=50)
    readId: str | None = Field(None, max_length=64, pattern=r"^[A-Za-z0-9_-]*$")   # the PDF read it came from


class WorkOrderPatch(Body):
    num: str | None = Field(None, max_length=40)
    company: str | None = Field(None, max_length=100)
    customer: str | None = Field(None, min_length=1, max_length=120)
    phone: str | None = Field(None, max_length=40)
    address: str | None = Field(None, max_length=250)
    description: str | None = Field(None, max_length=5000)
    priority: Priority | None = None
    status: Status | None = None
    appointmentDate: str | None = Field(None, pattern=DATE)
    appointmentTime: str | None = Field(None, pattern=TIME)
    assigneeIds: list[int] | None = Field(None, max_length=50)


class SeenIn(Body):
    seen: bool


class BulkIn(Body):
    ids: list[int] = Field(min_length=1, max_length=500)
    status: Status


TEXT_FIELDS = {"num": "num", "company": "company", "customer": "customer", "phone": "phone",
               "address": "address", "description": "description"}


def wo_dict(w, seen_ids):
    return {"id": w.id, "num": w.num, "company": w.company, "customer": w.customer, "phone": w.phone,
            "address": w.address, "description": w.description, "priority": w.priority, "status": w.status,
            "appointmentDate": w.appointment_date, "appointmentTime": w.appointment_time,
            "source": w.source, "created": ms(w.created_at),
            "assignees": sorted(a.user_id for a in w.assignees), "seen": w.id in seen_ids}


def get_wo(db, wo_id, me):
    """A work order in MY organization, or 404. Another org's work order looks exactly like
    one that doesn't exist."""
    w = db.get(WorkOrder, wo_id)
    if not w or w.org_id != me.org_id:
        raise HTTPException(404, "That work order doesn't exist")
    return w


def is_assigned(w, user):
    return any(a.user_id == user.id for a in w.assignees)


def _set_assignees(db, w, ids, me):
    ids = sorted(set(ids))
    if ids:
        ok = db.scalars(select(User.id).where(User.id.in_(ids), User.org_id == me.org_id,
                                              User.role == "contractor", User.active.is_(True))).all()
        if len(ok) != len(ids):
            raise HTTPException(400, "Jobs can only be assigned to active contractors in your organization")
    keep = {a.user_id: a for a in w.assignees if a.user_id in ids}
    w.assignees = [keep.get(i) or Assignment(user_id=i, assigned_by=me.id) for i in ids]


def _next_num(db, org_id):
    """My own WO-#### numbers. Numbers from PDFs (like Catalyst's 20053) don't count."""
    nums = db.scalars(select(WorkOrder.num).where(WorkOrder.org_id == org_id, WorkOrder.num.like("WO-%"))).all()
    best = max((int(m.group(1)) for n in nums if (m := re.fullmatch(r"WO-(\d+)", n))), default=0)
    return f"WO-{best + 1:04d}"


def _seen_ids(db, user):
    return set(db.scalars(select(Seen.work_order_id).where(Seen.user_id == user.id)).all())


@router.get("")
def list_work_orders(me: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(WorkOrder).where(WorkOrder.org_id == me.org_id).order_by(WorkOrder.created_at.desc())).all()
    seen = _seen_ids(db, me)
    return [wo_dict(w, seen) for w in rows]


@router.post("")
def create_work_order(body: WorkOrderIn, me: User = Depends(service_desk), db: Session = Depends(get_db)):
    customer = clean(body.customer)
    if not customer:
        raise HTTPException(422, "Customer name is required")
    w = WorkOrder(org_id=me.org_id, num=clean(body.num) or _next_num(db, me.org_id), company=clean(body.company),
                  customer=customer, phone=clean(body.phone), address=clean(body.address),
                  description=clean(body.description), priority=body.priority, status=body.status,
                  appointment_date=body.appointmentDate,
                  appointment_time=body.appointmentTime if body.appointmentDate else "",   # no day, no time
                  source=body.source, created_by=me.id)
    db.add(w)
    db.flush()
    _set_assignees(db, w, body.assigneeIds, me)
    db.add(Seen(work_order_id=w.id, user_id=me.id))
    if body.readId:
        reads.confirm(db, me, body.readId, w, typed_num=clean(body.num))
    db.commit()
    log.info("work order created org=%s wo=%s by=%s", me.org_id, w.id, me.id)
    return wo_dict(w, {w.id})


@router.patch("/{wo_id}")
def update_work_order(wo_id: int, body: WorkOrderPatch, me: User = Depends(current_user), db: Session = Depends(get_db)):
    w = get_wo(db, wo_id, me)
    sent = body.model_fields_set
    if me.role == "contractor":
        # Like a Jira assignee moving their issue along: status only, and only on their own jobs
        if sent - {"status"} or not is_assigned(w, me):
            log.warning("denied: contractor user=%s tried to edit wo=%s fields=%s", me.id, w.id, sorted(sent))
            raise HTTPException(403, "Contractors can only change the status of jobs they're assigned to")
    for field, attr in TEXT_FIELDS.items():
        if field in sent and getattr(body, field) is not None:
            if field == "num" and not clean(body.num):
                continue                     # a work order always has a number. Blank keeps the old one
            setattr(w, attr, clean(getattr(body, field)))
    if not w.customer:
        raise HTTPException(422, "Customer name is required")
    if body.priority is not None:
        w.priority = body.priority
    if body.status is not None:
        w.status = body.status
    if body.appointmentDate is not None:
        w.appointment_date = body.appointmentDate
    if body.appointmentTime is not None:
        w.appointment_time = body.appointmentTime
    if not w.appointment_date:
        w.appointment_time = ""                  # a time with no day doesn't mean anything
    if body.assigneeIds is not None:
        _set_assignees(db, w, body.assigneeIds, me)
    if me.role == "service_desk" and sent & (set(TEXT_FIELDS) | {"priority"}):
        reads.after_edit(db, w)
    w.updated_at = now()
    db.commit()
    return wo_dict(w, _seen_ids(db, me))


@router.delete("/{wo_id}")
def delete_work_order(wo_id: int, me: User = Depends(service_desk), db: Session = Depends(get_db)):
    w = get_wo(db, wo_id, me)
    db.delete(w)
    db.commit()
    log.info("work order deleted org=%s wo=%s by=%s", me.org_id, wo_id, me.id)
    return {"ok": True}


@router.put("/{wo_id}/seen")
def set_seen(wo_id: int, body: SeenIn, me: User = Depends(current_user), db: Session = Depends(get_db)):
    w = get_wo(db, wo_id, me)
    db.execute(delete(Seen).where(Seen.work_order_id == w.id, Seen.user_id == me.id))
    if body.seen:
        db.add(Seen(work_order_id=w.id, user_id=me.id))
    db.commit()
    return {"ok": True}


@router.post("/bulk-status")
def bulk_status(body: BulkIn, me: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(WorkOrder).where(WorkOrder.id.in_(body.ids), WorkOrder.org_id == me.org_id)).all()
    if len(rows) != len(set(body.ids)):
        raise HTTPException(404, "Some of those work orders don't exist")
    if me.role == "contractor" and not all(is_assigned(w, me) for w in rows):
        raise HTTPException(403, "Contractors can only change the status of jobs they're assigned to")
    for w in rows:
        w.status = body.status
        w.updated_at = now()
    db.commit()
    return {"ok": True, "count": len(rows)}
