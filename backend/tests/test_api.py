"""
Tests for sign-in, permissions, and the OWASP stuff. Each test signs up its own made-up
organizations, so they don't step on each other. Runs on a throwaway database.

    cd backend
    python -m pytest tests/test_api.py

That's a throwaway SQLite file, which is quick. To run the same tests on Postgres, point
SP_TEST_DATABASE_URL at a database whose name ends in _test. It gets wiped first:

    docker exec servicepilot-db createdb -U servicepilot servicepilot_test     (once)
    SP_TEST_DATABASE_URL=postgresql+psycopg://servicepilot:PASSWORD@127.0.0.1:5433/servicepilot_test \
        python -m pytest tests/test_api.py
"""
import os
import re
import tempfile
import threading
import time
import uuid
from datetime import timedelta
from pathlib import Path

from sqlalchemy import create_engine, make_url, text

_test_url = os.environ.get("SP_TEST_DATABASE_URL")
if _test_url:
    # Wipes everything in it, so it only works on a database named something_test.
    # Never the real one
    if not (make_url(_test_url).database or "").endswith("_test"):
        raise SystemExit("SP_TEST_DATABASE_URL has to be a database whose name ends in _test")
    with create_engine(_test_url).begin() as _c:
        _c.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
    os.environ["SP_DATABASE_URL"] = _test_url
else:
    os.environ["SP_DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/test.db"

import pytest                                   # noqa: E402
from fastapi.testclient import TestClient       # noqa: E402

import jobs                                     # noqa: E402
import security                                 # noqa: E402
import server                                   # noqa: E402
from parsers import ModelUnavailable, progress  # noqa: E402
from db import LoginSession, SessionLocal, now  # noqa: E402

PASSWORD = "correct horse battery 42"


@pytest.fixture(autouse=True)
def reset_limits():
    for lim in (security.failed_by_email, security.failed_by_ip, security.signups_by_ip,
                security.invite_checks_by_ip, security.uploads_by_user):
        lim.hits.clear()


class Browser:
    """One browser. Keeps its own cookies and CSRF token."""
    def __init__(self):
        self.c = TestClient(server.app)
        self.csrf = None
        self.me = None

    def _h(self, csrf):
        return {"X-CSRF-Token": self.csrf} if csrf and self.csrf else {}

    def get(self, url):
        return self.c.get(url)

    def post(self, url, json=None, csrf=True, headers=None, **kw):
        return self.c.post(url, json=json, headers=self._h(csrf) | (headers or {}), **kw)

    def patch(self, url, json, csrf=True):
        return self.c.patch(url, json=json, headers=self._h(csrf))

    def put(self, url, json, csrf=True):
        return self.c.put(url, json=json, headers=self._h(csrf))

    def delete(self, url, csrf=True):
        return self.c.delete(url, headers=self._h(csrf))

    def signed_in(self, r):
        assert r.status_code == 200, r.text
        self.me = r.json()
        self.csrf = self.me["csrfToken"]
        return self

    @property
    def id(self):
        return self.me["user"]["id"]


def email():
    return f"{uuid.uuid4().hex[:10]}@example.com"


def login(address, password=PASSWORD):
    return Browser().post("/api/auth/login", {"email": address, "password": password}, csrf=False)


def new_org(name="Rust Handyman"):
    b = Browser()
    return b.signed_in(b.post("/api/auth/signup", {"orgName": name, "name": "Desk Person", "email": email(),
                                                   "password": PASSWORD}, csrf=False))


def add_member(desk, role="contractor", name="Carl Contractor"):
    """Adds someone and signs them in through their invite link. Gives back their browser."""
    r = desk.post("/api/members", {"name": name, "email": email(), "role": role})
    assert r.status_code == 200, r.text
    b = Browser()
    return b.signed_in(b.post("/api/auth/invite/accept", {"token": r.json()["inviteToken"], "password": PASSWORD}, csrf=False))


def new_wo(desk, **kw):
    r = desk.post("/api/work-orders", {"customer": "Dana Whitfield", "address": "418 W 300 S", **kw})
    assert r.status_code == 200, r.text
    return r.json()


def find(browser, wo_id):
    return next(w for w in browser.get("/api/work-orders").json() if w["id"] == wo_id)


# ---------- Signing in ----------

def test_signup_cookie_flags():
    b = Browser()
    r = b.post("/api/auth/signup", {"orgName": "Acme", "name": "A", "email": email(), "password": PASSWORD}, csrf=False)
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/" in cookie
    b.signed_in(r)
    assert b.me["user"]["role"] == "service_desk" and b.me["user"]["isOwner"]
    assert "password" not in r.text.lower()
    assert b.get("/api/auth/me").json()["org"]["name"] == "Acme"


@pytest.mark.parametrize("pw", ["short", "password1234", "aaaaaaaaaaaaaaaa", "x" * 129])
def test_weak_passwords_rejected(pw):
    r = Browser().post("/api/auth/signup", {"orgName": "A", "name": "A", "email": email(), "password": pw}, csrf=False)
    assert r.status_code == 422


def test_duplicate_email_rejected():
    e = email()
    Browser().post("/api/auth/signup", {"orgName": "A", "name": "A", "email": e, "password": PASSWORD}, csrf=False)
    r = Browser().post("/api/auth/signup", {"orgName": "B", "name": "B", "email": e.upper(), "password": PASSWORD}, csrf=False)
    assert r.status_code == 409


def test_login_same_message_for_unknown_email_and_wrong_password():
    desk = new_org()
    e = desk.me["user"]["email"]
    a, b = login(e, "wrong password 123"), login(email(), "wrong password 123")
    assert a.status_code == b.status_code == 401 and a.json() == b.json()
    assert login(e.upper()).status_code == 200


def test_lockout_after_five_wrong_passwords():
    desk = new_org()
    e = desk.me["user"]["email"]
    for _ in range(5):
        assert login(e, "nope nope nope").status_code == 401
    assert login(e).status_code == 429          # even the right password is refused now


def test_logout_kills_session():
    desk = new_org()
    assert desk.post("/api/auth/logout").status_code == 200
    assert desk.get("/api/auth/me").status_code == 401
    assert desk.get("/api/work-orders").status_code == 401


def test_idle_session_expires():
    desk = new_org()
    with SessionLocal() as db:
        for s in db.query(LoginSession).filter_by(user_id=desk.id):
            s.last_seen_at = now() - timedelta(days=4)
        db.commit()
    assert desk.get("/api/auth/me").status_code == 401


def test_everything_needs_sign_in():
    anon = Browser()
    for url in ["/api/work-orders", "/api/members", "/api/invoices", "/api/auth/me"]:
        assert anon.get(url).status_code == 401, url
    for url in ["/api/work-orders", "/api/members", "/api/invoices", "/api/import"]:
        assert anon.c.post(url, json={}).status_code in (401, 422), url
    assert anon.c.post("/api/parse-work-order", files={"file": ("x.pdf", b"%PDF-", "application/pdf")}).status_code == 401


def test_change_password_signs_out_other_browsers():
    desk = new_org()
    second = Browser()
    second.signed_in(second.post("/api/auth/login", {"email": desk.me["user"]["email"], "password": PASSWORD}, csrf=False))
    r = second.post("/api/auth/password", {"current": PASSWORD, "new": "a brand new passphrase 7"})
    assert r.status_code == 200
    assert desk.get("/api/auth/me").status_code == 401        # the other browser got signed out
    assert second.get("/api/auth/me").status_code == 200      # the one that changed it stays in
    assert login(desk.me["user"]["email"]).status_code == 401
    assert login(desk.me["user"]["email"], "a brand new passphrase 7").status_code == 200


# ---------- CSRF and cross-site ----------

def test_csrf_token_required():
    desk = new_org()
    body = {"customer": "X"}
    assert desk.post("/api/work-orders", body, csrf=False).status_code == 403
    assert desk.c.post("/api/work-orders", json=body, headers={"X-CSRF-Token": "wrong"}).status_code == 403
    assert desk.post("/api/work-orders", body).status_code == 200


def test_cross_site_origin_blocked():
    desk = new_org()
    assert desk.post("/api/work-orders", {"customer": "X"}, headers={"Origin": "https://evil.example"}).status_code == 403
    assert desk.post("/api/work-orders", {"customer": "X"}, headers={"Origin": "http://testserver"}).status_code == 200


def test_form_posts_blocked():
    """A plain HTML form on another site can only send form or text bodies. Those get refused."""
    desk = new_org()
    r = desk.c.post("/api/auth/login", content="email=a&password=b", headers={"Content-Type": "text/plain"})
    assert r.status_code == 415
    r = desk.c.post("/api/auth/login", content="email=a&password=b",
                    headers={"Content-Type": "application/x-www-form-urlencoded"})
    assert r.status_code == 415


# ---------- One organization can't touch another's stuff ----------

def test_orgs_are_isolated():
    a, b = new_org("A Co"), new_org("B Co")
    a_con = add_member(a)
    wo = new_wo(a)
    assert wo["id"] not in [w["id"] for w in b.get("/api/work-orders").json()]
    assert b.patch(f"/api/work-orders/{wo['id']}", {"customer": "hacked"}).status_code == 404
    assert b.delete(f"/api/work-orders/{wo['id']}").status_code == 404
    assert b.put(f"/api/work-orders/{wo['id']}/seen", {"seen": True}).status_code == 404
    assert b.post("/api/work-orders/bulk-status", {"ids": [wo["id"]], "status": "done"}).status_code == 404
    # Can't put A's contractor on B's job, or link B's invoice to A's job
    b_wo = new_wo(b)
    assert b.patch(f"/api/work-orders/{b_wo['id']}", {"assigneeIds": [a_con.id]}).status_code == 400
    assert b.post("/api/invoices", {"workOrderId": wo["id"], "labor": {"desc": "x", "hours": 1, "rate": 1}}).status_code == 404
    # Can't see or change A's people
    assert a_con.id not in [m["id"] for m in b.get("/api/members").json()]
    assert b.patch(f"/api/members/{a_con.id}", {"active": False}).status_code == 404
    assert b.post(f"/api/members/{a_con.id}/invite").status_code == 404
    # And A's work order is untouched
    assert find(a, wo["id"])["customer"] == "Dana Whitfield"
    assert a_con.get("/api/work-orders").status_code == 200


def test_invoices_isolated():
    a, b = new_org(), new_org()
    inv = a.post("/api/invoices", {"labor": {"desc": "fix", "hours": 1, "rate": 10}}).json()
    assert inv["id"] not in [i["id"] for i in b.get("/api/invoices").json()]
    assert b.put(f"/api/invoices/{inv['id']}", {"labor": {"desc": "x", "hours": 0, "rate": 0}}).status_code == 404


# ---------- Contractors vs service desk ----------

def test_contractor_permissions():
    desk = new_org()
    con, other = add_member(desk), add_member(desk, name="Other Contractor")
    mine = new_wo(desk, assigneeIds=[con.id, other.id])
    not_mine = new_wo(desk)
    # Sees everything in the organization, like everyone in a Jira project does
    ids = [w["id"] for w in con.get("/api/work-orders").json()]
    assert mine["id"] in ids and not_mine["id"] in ids
    # But can't create, delete, edit, assign, add people, import or upload PDFs
    assert con.post("/api/work-orders", {"customer": "X"}).status_code == 403
    assert con.delete(f"/api/work-orders/{mine['id']}").status_code == 403
    assert con.patch(f"/api/work-orders/{mine['id']}", {"customer": "changed"}).status_code == 403
    assert con.patch(f"/api/work-orders/{mine['id']}", {"status": "done", "priority": "low"}).status_code == 403
    assert con.patch(f"/api/work-orders/{mine['id']}", {"assigneeIds": []}).status_code == 403
    assert con.post("/api/members", {"name": "X", "email": email(), "role": "service_desk"}).status_code == 403
    assert con.patch(f"/api/members/{con.id}", {"role": "service_desk"}).status_code == 403
    assert con.post("/api/import", {}).status_code == 403
    files = {"file": ("x.pdf", b"%PDF-1.4 nothing", "application/pdf")}
    assert con.c.post("/api/parse-work-order", files=files, headers={"X-CSRF-Token": con.csrf}).status_code == 403
    # Can move their own job along, but not someone else's
    assert con.patch(f"/api/work-orders/{mine['id']}", {"status": "progress"}).json()["status"] == "progress"
    assert con.patch(f"/api/work-orders/{not_mine['id']}", {"status": "done"}).status_code == 403
    assert con.post("/api/work-orders/bulk-status", {"ids": [mine["id"], not_mine["id"]], "status": "done"}).status_code == 403
    # Only the service desk sees everyone's email
    assert all("email" not in m for m in con.get("/api/members").json())
    assert all("email" in m for m in desk.get("/api/members").json())


def test_contractor_invoices():
    desk = new_org()
    con = add_member(desk)
    mine, not_mine = new_wo(desk, assigneeIds=[con.id]), new_wo(desk)
    labor = {"desc": "fixed it", "hours": 2, "rate": 25}
    assert con.post("/api/invoices", {"workOrderId": not_mine["id"], "labor": labor}).status_code == 403
    inv = con.post("/api/invoices", {"workOrderId": mine["id"], "labor": labor}).json()
    desk_inv = desk.post("/api/invoices", {"labor": labor}).json()
    assert [i["id"] for i in con.get("/api/invoices").json()] == [inv["id"]]       # only their own
    assert {inv["id"], desk_inv["id"]} <= {i["id"] for i in desk.get("/api/invoices").json()}
    assert con.put(f"/api/invoices/{desk_inv['id']}", {"labor": labor}).status_code == 404


def test_assign_multiple_contractors():
    desk = new_org()
    c1, c2 = add_member(desk), add_member(desk, name="Second")
    sd2 = add_member(desk, role="service_desk", name="Another Desk")
    ids = sorted([c1.id, c2.id])
    wo = new_wo(desk, assigneeIds=ids)
    assert wo["assignees"] == ids
    assert find(c2, wo["id"])["assignees"] == ids
    wo = desk.patch(f"/api/work-orders/{wo['id']}", {"assigneeIds": [ids[0]]}).json()
    assert wo["assignees"] == [ids[0]]
    # Service desk people aren't contractors, so they can't be put on a job
    assert desk.patch(f"/api/work-orders/{wo['id']}", {"assigneeIds": [sd2.id]}).status_code == 400
    # Deactivated contractors can't either
    desk.patch(f"/api/members/{ids[1]}", {"active": False})
    assert desk.patch(f"/api/work-orders/{wo['id']}", {"assigneeIds": ids}).status_code == 400


def test_seen_is_per_person():
    desk = new_org()
    con = add_member(desk)
    wo = new_wo(desk)
    assert find(desk, wo["id"])["seen"] is True
    assert find(con, wo["id"])["seen"] is False
    con.put(f"/api/work-orders/{wo['id']}/seen", {"seen": True})
    assert find(con, wo["id"])["seen"] is True


# ---------- Members and invites ----------

def test_invite_link_works_once():
    desk = new_org()
    token = desk.post("/api/members", {"name": "New", "email": email(), "role": "contractor"}).json()["inviteToken"]
    assert Browser().post("/api/auth/invite/check", {"token": token}, csrf=False).json()["name"] == "New"
    b = Browser().signed_in(Browser().post("/api/auth/invite/accept", {"token": token, "password": PASSWORD}, csrf=False))
    assert b.me["user"]["role"] == "contractor"
    assert Browser().post("/api/auth/invite/accept", {"token": token, "password": PASSWORD}, csrf=False).status_code == 404
    assert Browser().post("/api/auth/invite/check", {"token": "x" * 43}, csrf=False).status_code == 404


def test_pending_member_cant_sign_in():
    desk = new_org()
    e = email()
    desk.post("/api/members", {"name": "New", "email": e, "role": "contractor"})
    assert login(e).status_code == 401


def test_new_invite_link_replaces_old_and_resets_password():
    desk = new_org()
    con = add_member(desk)
    old = desk.post(f"/api/members/{con.id}/invite").json()["inviteToken"]
    new = desk.post(f"/api/members/{con.id}/invite").json()["inviteToken"]
    assert Browser().post("/api/auth/invite/check", {"token": old}, csrf=False).status_code == 404
    Browser().signed_in(Browser().post("/api/auth/invite/accept", {"token": new, "password": "my reset passphrase 9"}, csrf=False))
    assert con.get("/api/auth/me").status_code == 401        # the old session got signed out


def test_deactivate_signs_out_right_away():
    desk = new_org()
    con = add_member(desk)
    con_email = next(m["email"] for m in desk.get("/api/members").json() if m["id"] == con.id)
    assert con.get("/api/work-orders").status_code == 200
    desk.patch(f"/api/members/{con.id}", {"active": False})
    assert con.get("/api/work-orders").status_code == 401
    assert login(con_email).status_code == 401
    desk.patch(f"/api/members/{con.id}", {"active": True})
    assert login(con_email).status_code == 200


def test_cant_lock_yourself_out():
    desk = new_org()
    assert desk.patch(f"/api/members/{desk.id}", {"role": "contractor"}).status_code == 400
    assert desk.patch(f"/api/members/{desk.id}", {"active": False}).status_code == 400
    sd2 = add_member(desk, role="service_desk")
    assert sd2.patch(f"/api/members/{desk.id}", {"active": False}).status_code == 400      # the owner
    assert desk.patch(f"/api/members/{sd2.id}", {"role": "contractor"}).status_code == 200


# ---------- Injection, mass assignment, error handling ----------

def test_extra_fields_rejected():
    """Mass assignment: fields the endpoint doesn't expect make the whole request fail."""
    desk = new_org()
    assert desk.post("/api/members", {"name": "X", "email": email(), "role": "contractor", "isOwner": True}).status_code == 422
    wo = new_wo(desk)
    assert desk.patch(f"/api/work-orders/{wo['id']}", {"org_id": 1}).status_code == 422
    assert desk.post("/api/members", {"name": "X", "email": email(), "role": "admin"}).status_code == 422
    assert desk.post("/api/invoices", {"labor": {"desc": "x", "hours": 1, "rate": 1}, "total": 0.01}).status_code == 422


def test_invoice_totals_worked_out_on_server():
    desk = new_org()
    inv = desk.post("/api/invoices", {"labor": {"desc": "fix", "hours": 2, "rate": 25},
                                      "items": [{"desc": "valve", "qty": 3, "cost": 1.5, "type": "Part"}]}).json()
    assert inv["total"] == 54.5 and inv["labor"]["amount"] == 50 and inv["items"][0]["amount"] == 4.5
    assert inv["num"] == 101
    assert desk.post("/api/invoices", {"labor": {"desc": "again", "hours": 1, "rate": 1}}).json()["num"] == 102
    assert desk.post("/api/invoices", {"labor": {"desc": "x", "hours": -1, "rate": 1}}).status_code == 422


def test_sql_injection_is_just_text():
    desk = new_org()
    evil = "Robert'); DROP TABLE work_orders;--"
    wo = new_wo(desk, customer=evil)
    assert wo["customer"] == evil
    assert len(desk.get("/api/work-orders").json()) == 1
    assert login("' OR 1=1 --", "' OR '1'='1").status_code == 401


def test_xss_stored_as_text_and_page_has_csp():
    desk = new_org()
    payload = '<img src=x onerror="alert(document.cookie)"><script>alert(1)</script>'
    new_wo(desk, customer=payload, description=payload)
    r = desk.get("/api/work-orders")
    assert r.headers["content-type"].startswith("application/json")
    assert r.json()[0]["customer"] == payload        # exact text back. The page shows it with textContent/escapeHtml
    page = desk.get("/")
    csp = page.headers["content-security-policy"]
    assert "script-src 'self'" in csp and "unsafe-inline" not in csp and "frame-ancestors 'none'" in csp
    assert page.headers["x-content-type-options"] == "nosniff" and page.headers["x-frame-options"] == "DENY"
    assert r.headers["cache-control"] == "no-store"


def test_frontend_has_no_inline_scripts():
    """The CSP blocks inline JavaScript and styles. This makes sure there isn't any to block,
    so the page works and an injected onclick= could never run."""
    root = Path(server.FRONTEND)
    html = (root / "index.html").read_text()
    js = (root / "app.js").read_text()
    assert not re.search(r"\son[a-z]+\s*=", html), "inline event handler in index.html"
    assert not re.search(r"<script(?![^>]*\bsrc=)", html), "inline <script> in index.html"
    assert not re.search(r"""\son[a-z]+=["'\\]""", js), "inline event handler in a template in app.js"
    assert not re.search(r"\sstyle=", html) and not re.search(r"""\sstyle=["'\\]""", js), "inline style (blocked by CSP)"
    assert "eval(" not in js and "new Function" not in js and "document.write" not in js


def test_validation_errors_dont_echo_input():
    r = Browser().post("/api/auth/login", {"email": "a@b.co", "password": ["my secret pw"]}, csrf=False)
    assert r.status_code == 422 and "my secret pw" not in r.text


def test_docs_off_and_unknown_api_is_404():
    b = Browser()
    assert b.get("/docs").status_code == 404 and b.get("/openapi.json").status_code == 404
    r = b.get("/api/nope")
    assert r.status_code == 404 and r.json()["detail"]


def test_too_big_body_refused():
    desk = new_org()
    assert desk.post("/api/work-orders", {"customer": "x", "description": "y" * (3 * 1024 * 1024)}).status_code == 413


def test_long_fields_refused():
    desk = new_org()
    assert desk.post("/api/work-orders", {"customer": "x" * 500}).status_code == 422


def test_import_from_browser():
    desk = new_org()
    r = desk.post("/api/import", {
        "workOrders": [{"id": "id-abc", "num": "WO-0001", "customer": "Maria Chen", "priority": "high",
                        "status": "scheduled", "appointmentDate": "2026-12-01", "created": 1790000000000}],
        "invoices": [{"workOrderId": "id-abc", "custName": "Maria Chen", "labor": {"desc": "x", "hours": 1, "rate": 25},
                      "items": [], "created": 1790000000000}]})
    assert r.status_code == 200, r.text
    wo = desk.get("/api/work-orders").json()[0]
    assert wo["num"] == "WO-0001" and wo["source"] == "import"
    assert desk.get("/api/invoices").json()[0]["workOrderId"] == wo["id"]


# ---------- Reading PDFs in the background ----------

FIXTURE = Path(__file__).parent / "fixtures" / "header_rows.pdf"


def upload(b, data, name="wo.pdf"):
    return b.c.post("/api/parse-work-order", files={"file": (name, data, "application/pdf")},
                    headers={"X-CSRF-Token": b.csrf})


def wait_for(b, job_id, seconds=60):
    end = time.time() + seconds
    while time.time() < end:
        r = b.get(f"/api/parse-work-order/{job_id}").json()
        if r["status"] in ("done", "failed"):
            return r
        time.sleep(0.2)
    raise AssertionError("the job never finished")


def test_pdf_gets_read_in_the_background():
    desk = new_org()
    r = upload(desk, FIXTURE.read_bytes())
    assert r.status_code == 202
    job_id = r.json()["jobId"]
    job = wait_for(desk, job_id)
    assert job["status"] == "done" and job["result"]["workOrder"]["customer"]
    # Only the person who uploaded it can see it. Not another service desk person, not another org
    assert add_member(desk, role="service_desk").get(f"/api/parse-work-order/{job_id}").status_code == 404
    assert new_org().get(f"/api/parse-work-order/{job_id}").status_code == 404
    assert desk.get("/api/parse-work-order/made-up-id").status_code == 404


def test_broken_pdf_fails_cleanly():
    desk = new_org()
    assert upload(desk, b"not a pdf at all").status_code == 400
    job = wait_for(desk, upload(desk, b"%PDF-1.4 NOTWO broken").json()["jobId"])
    assert job["status"] == "failed" and job["code"] == 422 and job["error"]


def test_model_down_keeps_details_out_of_the_browser(monkeypatch):
    def down(path):
        raise ModelUnavailable("Couldn't reach Ollama at http://127.0.0.1:11434 ([Errno 111] Connection refused)")
    monkeypatch.setattr(jobs, "parse_work_order", down)
    desk = new_org()
    job = wait_for(desk, upload(desk, FIXTURE.read_bytes()).json()["jobId"])
    assert job["status"] == "failed" and job["code"] == 503
    assert "11434" not in job["error"] and "Errno" not in job["error"] and "by hand" in job["error"]


def test_too_many_waiting(monkeypatch):
    monkeypatch.setattr(jobs, "MAX_PER_USER", 0)
    desk = new_org()
    assert upload(desk, FIXTURE.read_bytes()).status_code == 429


def test_place_in_line(monkeypatch):
    """Three PDFs at once with two readers: the first two get read, and the second waits
    for the first to finish with the AI. The third waits for a reader."""
    gate = threading.Event()

    def slow(path):
        progress.note("waiting_for_ai")
        gate.wait(10)
        return {"workOrder": {}, "warnings": [], "method": "model", "source": "text"}
    monkeypatch.setattr(jobs, "parse_work_order", slow)
    desk = new_org()
    ids = [upload(desk, b"%PDF-1.4 x").json()["jobId"] for _ in range(3)]
    time.sleep(0.5)
    first, second, third = (desk.get(f"/api/parse-work-order/{i}").json() for i in ids)
    gate.set()
    assert first["status"] == second["status"] == "waiting_for_ai"
    assert first["aiAhead"] == 0 and second["aiAhead"] == 1
    assert third["status"] == "waiting" and third["ahead"] == 2
    for i in ids:
        assert wait_for(desk, i)["status"] == "done"
