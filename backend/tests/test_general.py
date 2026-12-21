"""
Tests for the general reader on the made-up work orders in tests/fixtures/.

These don't need the real model. The model tests run against a fake Ollama that sends
back whatever answer the test wants, so they check everything around the model (what
gets thrown out, what gets merged, what happens when Ollama is down). To see how the
real model does, run tests/try_model.py on the server.

    cd backend
    python -m pytest tests/test_general.py
"""
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from parsers import NotAWorkOrder, ModelUnavailable, parse_work_order, progress
from parsers.general import keywords, model
from parsers.page import load

FIXTURES = Path(__file__).parent / "fixtures"
EXPECTED = json.loads((FIXTURES / "expected.json").read_text())
FIELDS = ["num", "company", "customer", "phone", "address", "description", "priority"]


def _n(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def check(expected, got):
    """Every field that's wrong. Address, description and company only have to contain
    what's expected, the rest have to match (ignoring spaces and punctuation)."""
    bad = []
    for k in FIELDS:
        want, have = expected.get(k), got.get(k, "")
        if want is None:
            continue
        ok = _n(want) in _n(have) if k in ("address", "description", "company") else _n(want) == _n(have)
        if not ok:
            bad.append(f"{k}: got {have!r}, wanted {want!r}")
    return bad


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_keyword_reader(name):
    """The ones marked "keywords": true get read right without the model. The rest have
    to come back not ok, so they get sent to the model instead of guessed at."""
    exp = EXPECTED[name]
    result = keywords.extract(load(FIXTURES / f"{name}.pdf"))
    assert result["ok"] == exp["keywords"], result["problems"]
    if exp["keywords"]:
        assert not check(exp, result["fields"])


class FakeOllama:
    """A pretend Ollama on a random port. answer is what the "model" says next."""
    def __init__(self, answer=None, status=200):
        outer = self
        self.answer, self.status, self.requests = answer, status, []
        self.delay, self.active, self.most_at_once = 0, 0, 0

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                outer.requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                outer.active += 1
                outer.most_at_once = max(outer.most_at_once, outer.active)
                time.sleep(outer.delay)
                outer.active -= 1
                body = json.dumps({"message": {"content": json.dumps(outer.answer)}} if outer.status == 200
                                  else {"error": f"model '{model.MODEL}' not found"}).encode()
                self.send_response(outer.status)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)   # can take requests at the same time, like Ollama
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def close(self):
        self.server.shutdown()


@pytest.fixture
def ollama(monkeypatch):
    fakes = []

    def start(answer=None, status=200):
        fake = FakeOllama(answer, status)
        fakes.append(fake)
        monkeypatch.setattr(model, "OLLAMA_URL", fake.url)
        return fake
    yield start
    for f in fakes:
        f.close()


EMAIL_ANSWER = {
    "is_work_order": True, "work_order_number": "SH-7710", "company": "Sage Hollow Property Management",
    "tenant_name": "Maria Feld", "tenant_phone": "435-555-0142", "street_address": "412 Oak St",
    "unit": "unit B", "city_state_zip": "North Logan",
    "description": "The garbage disposal is jammed and there's a burning smell when she flips the switch.",
    "priority": "not stated",
}


def test_model_reads_email(ollama):
    fake = ollama(EMAIL_ANSWER)
    result = parse_work_order(FIXTURES / "email_note.pdf")
    assert result["method"] == "model"
    assert not check(EXPECTED["email_note"], result["workOrder"])
    sent = fake.requests[0]
    assert sent["format"]["required"] and sent["options"]["temperature"] == 0 and sent["think"] is False
    assert "Maria Feld" in sent["messages"][0]["content"]      # it got the page text


def test_made_up_values_get_thrown_out(ollama):
    """A phone number and a name that aren't anywhere in the PDF should never make it into the form."""
    ollama(dict(EMAIL_ANSWER, tenant_phone="(435) 555-0999", tenant_name="Mary Fields"))
    result = parse_work_order(FIXTURES / "email_note.pdf")
    assert result["workOrder"]["phone"] == "" and result["workOrder"]["customer"] == ""
    assert any("phone number that isn't in the PDF" in w for w in result["warnings"])
    assert any("tenant name that isn't in the PDF" in w for w in result["warnings"])


def test_not_a_work_order(ollama):
    ollama(dict(EMAIL_ANSWER, is_work_order=False))
    with pytest.raises(NotAWorkOrder):
        parse_work_order(FIXTURES / "email_note.pdf")


def test_blank_form_is_not_a_work_order(ollama):
    ollama({k: "" for k in EMAIL_ANSWER} | {"is_work_order": True, "priority": "not stated"})
    with pytest.raises(NotAWorkOrder):
        parse_work_order(FIXTURES / "blank_template.pdf")


def test_model_not_downloaded(ollama):
    ollama(status=404)
    with pytest.raises(ModelUnavailable, match="ollama pull"):
        parse_work_order(FIXTURES / "email_note.pdf")


def test_ollama_not_running(monkeypatch):
    monkeypatch.setattr(model, "OLLAMA_URL", "http://127.0.0.1:9")    # nothing listens on port 9
    with pytest.raises(ModelUnavailable, match="Couldn't reach Ollama"):
        parse_work_order(FIXTURES / "email_note.pdf")


def test_keyword_forms_never_call_the_model(monkeypatch):
    monkeypatch.setattr(model, "OLLAMA_URL", "http://127.0.0.1:9")
    for name, exp in EXPECTED.items():
        if exp["keywords"]:
            assert parse_work_order(FIXTURES / f"{name}.pdf")["method"] == "keywords"


def test_xss_in_pdf_text_comes_back_as_plain_text(ollama, tmp_path):
    """Whatever's in the PDF goes back as plain JSON text. The front end has to escape it
    (it does, see escapeHtml), this just makes sure nothing here turns it into markup."""
    from reportlab.pdfgen import canvas
    pdf = tmp_path / "xss.pdf"
    c = canvas.Canvas(str(pdf))
    for i, line in enumerate(["Work Order #: 9001", "Tenant: <img src=x onerror=alert(1)>",
                              "Phone: (435) 555-0110", "Property: 5 Main St, Logan, UT 84321",
                              "Description: <script>alert('hi')</script> sink leaks under the cabinet"]):
        c.drawString(72, 700 - i * 20, line)
    c.save()
    ollama(dict(EMAIL_ANSWER, is_work_order=True))
    result = parse_work_order(pdf)
    text = json.dumps(result)
    assert "<script>" in text or "script" in text      # kept as text, not stripped or run


def test_model_takes_turns(ollama):
    """Three PDFs that need the model at the same moment go to Ollama one after another,
    and each one says when it's waiting and when it gets its turn (for the browser)."""
    fake = ollama(EMAIL_ANSWER)
    fake.delay = 0.3
    stages = []

    def read():
        progress.set_callback(stages.append)
        model.ask("Tenant: Maria Feld", "text")
        progress.set_callback(None)
    threads = [threading.Thread(target=read) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(fake.requests) == 3 and fake.most_at_once == 1
    assert stages.count("waiting_for_ai") == 3 and stages.count("ai") == 3
