"""
Keeps every PDF the reader reads, so the reader can learn from the fixes people make.

    upload   ->  jobs.py reads it and saves a pdf_reads row: the page text the model sees,
                 what the reader filled in, and which reader did it. The browser gets a readId
    save     ->  the browser sends the readId with the new work order, and what got saved
                 goes in final_fields. That's the right answer, along with which fields the
                 person had to fix
    edit     ->  a later fix by the service desk updates final_fields too

tools/export_reads.py turns the saved ones into real test and training examples, and says
how often each reader gets each field right on real uploads.

About 1 in 5 reads is marked "test" and never trained on, so there's always a set of real
work orders the model hasn't seen to check a new round against. The same PDF uploaded twice
always lands on the same side, so a test can't leak into training.

What's kept and for how long: the page text has tenant names and phone numbers in it, the
same as the work order itself. It stays in the database on the box, under the organization,
and goes when the work order is deleted. Reads nobody saved a work order from are deleted
after two weeks. The PDF itself is never kept.
"""
import hashlib
import json
import logging
import re
import secrets
from datetime import timedelta

from sqlalchemy import delete, select

from db import PdfRead, SessionLocal, now

log = logging.getLogger("servicepilot.reads")

FIELDS = ("num", "company", "customer", "phone", "address", "description", "priority")
KEEP_UNSAVED = timedelta(days=14)
TEST_SHARE = 5            # 1 in this many reads is held out for testing
AUTO_NUM = re.compile(r"WO-\d+")


def _same(field, a, b):
    if field == "phone":           # (435) 555-0101 and 435-555-0101 are the same number
        return re.sub(r"\D", "", a or "") == re.sub(r"\D", "", b or "")
    return " ".join((a or "").split()) == " ".join((b or "").split())


def changed(read, final):
    """The fields someone had to fix: what the reader filled in vs what got saved."""
    return [f for f in FIELDS if not _same(f, read.get(f, ""), final.get(f, ""))]


def _split(text, read):
    key = text or json.dumps(read, sort_keys=True)
    return "test" if int(hashlib.sha256(key.encode()).hexdigest()[:8], 16) % TEST_SHARE == 0 else "train"


def record(org_id, user_id, filename, outcome, result=None, notes=None):
    """Saves one read. Gives back the readId for the browser, or None if there's nothing worth
    keeping. Never raises: if keeping it fails, the upload still works."""
    try:
        notes = notes or {}
        text = notes.get("page_text")
        if outcome == "failed" and not text:
            return None                    # a broken PDF, nothing to learn from
        wo = (result or {}).get("workOrder") or {}
        read = {f: str(wo.get(f) or "") for f in FIELDS} if wo else {}
        answer = notes.get("model_answer")
        token = secrets.token_urlsafe(16)
        with SessionLocal() as db:
            db.add(PdfRead(org_id=org_id, token=token, uploaded_by=user_id, filename=(filename or "")[-120:],
                           outcome=outcome, method=(result or {}).get("method", ""),
                           source=(result or {}).get("source") or notes.get("source", ""),
                           model=str(notes.get("model", ""))[:60] if answer is not None else "",
                           page_text=text, read_fields=json.dumps(read),
                           model_answer=json.dumps(answer) if answer is not None else None,
                           split=_split(text, read)))
            # Reads nobody made a work order from don't hang around
            db.execute(delete(PdfRead).where(PdfRead.work_order_id.is_(None),
                                             PdfRead.created_at < now() - KEEP_UNSAVED))
            db.commit()
        return token
    except Exception:
        log.exception("couldn't keep the read for %s", filename)
        return None


def _fields(w, typed_num=None):
    out = {"num": w.num, "company": w.company, "customer": w.customer, "phone": w.phone,
           "address": w.address, "description": w.description, "priority": w.priority}
    if typed_num is not None:
        out["num"] = typed_num            # what the person kept, not the WO-#### the server made up
    return out


def confirm(db, me, token, w, typed_num):
    """Links a new work order to the read it was filled in from. Part of the work order's own
    save, so it's committed with it. Only the person who uploaded it, in the same organization,
    and only once."""
    r = db.scalar(select(PdfRead).where(PdfRead.token == token, PdfRead.org_id == me.org_id,
                                        PdfRead.uploaded_by == me.id, PdfRead.work_order_id.is_(None)))
    if not r:
        log.info("readId not usable org=%s user=%s", me.org_id, me.id)
        return
    final = _fields(w, typed_num)
    r.work_order_id = w.id
    r.final_fields = json.dumps(final)
    r.changed = ",".join(changed(json.loads(r.read_fields), final))
    r.confirmed_by, r.confirmed_at = me.id, now()


def after_edit(db, w):
    """A service desk fix after the first save counts as a correction too."""
    r = db.scalar(select(PdfRead).where(PdfRead.work_order_id == w.id))
    if not r or r.final_fields is None:
        return
    before = json.loads(r.final_fields)
    final = _fields(w)
    if before.get("num") == "" and AUTO_NUM.fullmatch(final["num"] or ""):
        final["num"] = ""                 # still the made-up WO number, the PDF didn't have one
    if final != before:
        r.final_fields = json.dumps(final)
        r.changed = ",".join(changed(json.loads(r.read_fields), final))
        r.edited_at = now()
