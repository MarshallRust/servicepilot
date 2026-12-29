"""
Keeping PDF reads so the reader can learn from fixes (reads.py, tools/export_reads.py).

    cd backend
    python -m pytest tests/test_reads.py
"""
import json
from pathlib import Path

import pytest
from sqlalchemy import select

import jobs
import reads
import security
from db import PdfRead, SessionLocal, WorkOrder
from parsers.general import model
from tests.test_api import FIXTURE, add_member, new_org, new_wo, upload, wait_for

EMAIL_NOTE = Path(__file__).parent / "fixtures" / "email_note.pdf"     # needs the AI model to read


@pytest.fixture(autouse=True)
def reset_limits():
    for lim in (security.failed_by_email, security.failed_by_ip, security.signups_by_ip,
                security.invite_checks_by_ip, security.uploads_by_user):
        lim.hits.clear()


def read_row(read_id):
    with SessionLocal() as db:
        return db.scalar(select(PdfRead).where(PdfRead.token == read_id))


def read_pdf(b, path=FIXTURE):
    job = wait_for(b, upload(b, path.read_bytes(), path.name).json()["jobId"])
    assert job["status"] == "done", job
    return job["result"]


def save_from(b, result, **changes):
    w = result["workOrder"]
    body = {k: w[k] for k in ("num", "company", "customer", "phone", "address", "description", "priority")}
    body.update(changes)
    r = b.post("/api/work-orders", {**body, "source": result["method"], "readId": result["readId"]})
    assert r.status_code == 200, r.text
    return r.json()


def test_a_read_is_kept_with_the_page_text():
    desk = new_org()
    result = read_pdf(desk)
    assert result["readId"]
    r = read_row(result["readId"])
    assert r.method == "keywords" and r.outcome == "read" and r.source == "text"
    assert result["workOrder"]["customer"] in r.page_text
    assert json.loads(r.read_fields)["customer"] == result["workOrder"]["customer"]
    assert r.split in ("test", "train") and r.work_order_id is None and r.model_answer is None


def test_saving_records_the_right_answer_and_what_got_fixed():
    desk = new_org()
    result = read_pdf(desk)
    wo = save_from(desk, result, customer="Someone Else", phone=result["workOrder"]["phone"].replace("-", " "))
    r = read_row(result["readId"])
    assert r.work_order_id == wo["id"] and r.confirmed_by == desk.id and r.confirmed_at
    assert json.loads(r.final_fields)["customer"] == "Someone Else"
    assert r.changed == "customer"            # the phone is the same number, just written differently


def test_a_later_fix_counts_too():
    desk = new_org()
    result = read_pdf(desk)
    wo = save_from(desk, result)
    assert read_row(result["readId"]).changed == ""
    assert desk.patch(f"/api/work-orders/{wo['id']}", {"address": "1 Fixed St, Logan"}).status_code == 200
    r = read_row(result["readId"])
    assert r.changed == "address" and r.edited_at and json.loads(r.final_fields)["address"] == "1 Fixed St, Logan"


def test_blank_number_keeps_the_old_one_and_the_made_up_number_isnt_the_answer():
    desk = new_org()
    result = read_pdf(desk)
    wo = save_from(desk, result, num="")
    assert wo["num"].startswith("WO-")
    r = read_row(result["readId"])
    assert json.loads(r.final_fields)["num"] == ""          # the server's WO number isn't what's on the PDF
    assert desk.patch(f"/api/work-orders/{wo['id']}", {"num": "", "description": "Fixed it"}).json()["num"] == wo["num"]
    assert json.loads(read_row(result["readId"]).final_fields)["num"] == ""


def test_a_read_id_only_works_for_its_uploader_once():
    desk = new_org()
    result = read_pdf(desk)
    other_org = new_org()
    other_desk = add_member(desk, role="service_desk")
    for b in (other_org, other_desk):
        new_wo(b, readId=result["readId"])                   # the work order saves, the read just isn't linked
        assert read_row(result["readId"]).work_order_id is None
    first = save_from(desk, result)
    second = save_from(desk, result)
    assert read_row(result["readId"]).work_order_id == first["id"] != second["id"]


def test_odd_read_ids_are_refused():
    desk = new_org()
    assert desk.post("/api/work-orders", {"customer": "X", "readId": "<script>"}).status_code == 422
    assert desk.post("/api/work-orders", {"customer": "X", "readId": "x" * 65}).status_code == 422


def test_model_down_still_keeps_the_read_for_a_hand_filled_work_order(monkeypatch):
    def down(text, source):
        raise model.ModelUnavailable("Couldn't reach Ollama")
    monkeypatch.setattr(model, "ask", down)
    desk = new_org()
    job = wait_for(desk, upload(desk, EMAIL_NOTE.read_bytes(), "email_note.pdf").json()["jobId"])
    assert job["status"] == "failed" and job["code"] == 503 and job["readId"]
    wo = new_wo(desk, readId=job["readId"], description="Typed in by hand")
    r = read_row(job["readId"])
    assert r.outcome == "model_unavailable" and r.method == "" and r.page_text and r.work_order_id == wo["id"]
    assert "customer" in r.changed.split(",") and "description" in r.changed.split(",")


def test_the_model_answer_is_kept_when_the_model_reads_it(monkeypatch):
    answer = {"is_work_order": True, "work_order_number": "", "company": "", "tenant_name": "", "tenant_phone": "",
              "street_address": "", "unit": "", "city_state_zip": "", "description": "", "priority": "not stated"}
    monkeypatch.setattr(model, "ask", lambda text, source: dict(answer, tenant_name=_name_in(text)))
    desk = new_org()
    result = read_pdf(desk, EMAIL_NOTE)
    r = read_row(result["readId"])
    assert r.method == "model" and r.model == model.MODEL and json.loads(r.model_answer)["tenant_name"]


def _name_in(text):
    """Any two capitalized words on the page, so the made-up answer passes the in-the-PDF check."""
    import re
    return re.search(r"\b[A-Z][a-z]+ [A-Z][a-z]+\b", text).group(0)


def test_deleting_the_work_order_deletes_the_read():
    desk = new_org()
    result = read_pdf(desk)
    wo = save_from(desk, result)
    assert desk.delete(f"/api/work-orders/{wo['id']}").status_code == 200
    assert read_row(result["readId"]) is None


def test_reads_nobody_saved_go_after_two_weeks():
    desk = new_org()
    result = read_pdf(desk)
    with SessionLocal() as db:
        r = db.scalar(select(PdfRead).where(PdfRead.token == result["readId"]))
        r.created_at = r.created_at - reads.KEEP_UNSAVED - reads.timedelta(days=1)
        db.commit()
    read_pdf(desk)                     # the next read tidies up
    assert read_row(result["readId"]) is None


def test_keeping_a_read_never_breaks_an_upload(monkeypatch):
    def broken(*a, **kw):
        raise RuntimeError("database fell over")
    monkeypatch.setattr(reads, "SessionLocal", broken)
    desk = new_org()
    job = wait_for(desk, upload(desk, FIXTURE.read_bytes()).json()["jobId"])
    assert job["status"] == "done" and "readId" not in job["result"] and job["result"]["workOrder"]["customer"]


def test_a_broken_pdf_keeps_nothing():
    desk = new_org()
    job = wait_for(desk, upload(desk, b"%PDF-1.4 NOTWO broken").json()["jobId"])
    assert job["status"] == "failed" and "readId" not in job


def test_same_pdf_always_lands_on_the_same_side():
    assert len({reads._split("the same page text", {}) for _ in range(5)}) == 1
    sides = [reads._split(f"page {i}", {}) for i in range(500)]
    assert 60 < sides.count("test") < 140          # about 1 in 5


def test_export_writes_test_and_training_files(tmp_path, capsys, monkeypatch):
    from tools import export_reads
    desk = new_org()
    results = [read_pdf(desk) for _ in range(2)]
    for res in results:
        save_from(desk, res, customer="Right Name")
    monkeypatch.setattr("sys.argv", ["export_reads", "--out", str(tmp_path), "--org", str(desk.me["org"]["id"])])
    export_reads.main()
    out = capsys.readouterr().out
    assert "Saved as work orders: 2" in out and "keywords" in out
    rows = [json.loads(line) for f in ("real_test.jsonl", "real_train.jsonl") for line in open(tmp_path / f)]
    assert len(rows) == 2
    for row in rows:
        assert row["expected"]["customer"] == "Right Name" and row["fixed"] == ["customer"] and row["text"]
        assert set(row) >= {"name", "text", "source", "expected"}      # what training/score.py reads
    assert oct((tmp_path / "real_test.jsonl").stat().st_mode)[-3:] == "600"


def test_work_order_source_still_works_without_a_read():
    desk = new_org()
    wo = new_wo(desk)
    with SessionLocal() as db:
        assert db.get(WorkOrder, wo["id"]).source == "manual"
        assert db.scalar(select(PdfRead).where(PdfRead.work_order_id == wo["id"])) is None
    assert jobs.KEEP_FOR > 0
