"""
The fallback for PDFs the keyword reader can't make sense of, like a plain email or a
form with labels it's never seen. It sends the page's text to a small model running in
Ollama on the same machine, so nothing leaves the house.

The model fills in a fixed JSON shape (Ollama forces it to, so it can't ramble or send
back broken JSON). Small models do make things up sometimes, so every value it sends
back has to actually be in the PDF's text. Anything that isn't gets thrown out with a
warning. Better a blank field than a phone number that's off by two digits.

Settings, all optional, read from environment variables:
    SP_MODEL           which model to use, default qwen3.5:0.8b (it fits on the 8 GB box).
                       servicepilot-reader once that's trained and scored (see training/)
    SP_OLLAMA_URL      where Ollama is, default http://127.0.0.1:11434
    SP_MODEL_TIMEOUT   seconds to wait before giving up, default 240
"""
import json
import os
import re
import threading
import urllib.error
import urllib.request

from .. import progress, trace
from .keywords import PHONE, address, match_label

MODEL = os.environ.get("SP_MODEL", "qwen3.5:0.8b")
OLLAMA_URL = os.environ.get("SP_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
TIMEOUT = int(os.environ.get("SP_MODEL_TIMEOUT", "240"))
MAX_CHARS = 8000      # about two pages of text. A work order is way under this
_turn = threading.Lock()

FIELDS = ["is_work_order", "work_order_number", "company", "tenant_name", "tenant_phone",
          "street_address", "unit", "city_state_zip", "description", "priority"]
SCHEMA = {
    "type": "object",
    "properties": {
        "is_work_order": {"type": "boolean"},
        **{f: {"type": "string"} for f in FIELDS[1:-1]},
        "priority": {"type": "string", "enum": ["low", "normal", "high", "urgent", "not stated"]},
    },
    "required": FIELDS,
}

PROMPT = """You're reading a maintenance work order that a property management company sent to a handyman.
The text below came from a PDF{scan_note}. Fill in each field by copying words exactly as they appear in the text.
If something isn't in the text, use an empty string. Never guess or make anything up.

- is_work_order: false if this isn't a work order or repair request at all (a lease, an invoice, an ad)
- work_order_number: the order's ID (work order #, ticket, reference number). Not a date, phone number or zip
- company: the property management company that sent it
- tenant_name: the tenant, resident or on-site contact for the job. Not the property manager, not whoever typed up the order, and not the handyman or vendor
- tenant_phone: that person's phone number. Not the management office's number
- street_address: the street number and street of the property where the work is
- unit: the unit, apartment or suite, if it's written separately from the street
- city_state_zip: the city, state and zip of the property
- description: what needs to be fixed, copied from the text. Leave out instructions meant for the vendor
- priority: low, normal, high or urgent if the order says one (emergency means urgent, routine means normal). "not stated" if it doesn't say

Work order text:
<<<
{text}
>>>"""


class ModelUnavailable(Exception):
    """Ollama isn't running, the model isn't downloaded, or it took too long."""


def _norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def prompt_for(text, source):
    """The exact message the model gets. training/make_data.py builds its examples with this
    too, so the trained model sees the same wording it was trained on."""
    return PROMPT.format(text=text[:MAX_CHARS],
                         scan_note=" (it was a scan, so the OCR may have small mistakes)" if source == "ocr" else "")


def ask(text, source):
    """Sends the text to the model and gives back its raw answer as a dict."""
    body = json.dumps({
        "model": MODEL,
        "messages": [{"role": "user", "content": prompt_for(text, source)}],
        "format": SCHEMA,
        "stream": False,
        "think": False,                       # qwen3.5 "thinks" out loud by default, which is slow and not needed here
        # No penalties for repeating words. Ollama's qwen3.5 settings come with presence_penalty 1.5,
        # which is meant for chatting and pushes the model away from copying the page word for word.
        # Copying word for word is the whole job here, and it's how the model was trained and scored
        "options": {"temperature": 0, "num_ctx": 8192, "presence_penalty": 0, "repeat_penalty": 1},
        "keep_alive": "15m",                  # stays loaded for 15 minutes after a PDF so the next one is quicker
    }).encode()
    req = urllib.request.Request(f"{OLLAMA_URL}/api/chat", data=body, headers={"Content-Type": "application/json"})
    # Only one PDF at a time gets the model. The laptop's CPU can only really run it once
    # anyway, and this way the browser can say "waiting behind 1 other PDF" (see jobs.py)
    progress.note("waiting_for_ai")
    with _turn:
        progress.note("ai")
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as res:
                reply = json.load(res)
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")
            if e.code == 404 or "not found" in detail:
                raise ModelUnavailable(f"The model {MODEL} isn't downloaded on the server (ollama pull {MODEL})")
            raise ModelUnavailable(f"Ollama gave back an error: {detail[:200]}")
        except (urllib.error.URLError, ConnectionError) as e:
            raise ModelUnavailable(f"Couldn't reach Ollama at {OLLAMA_URL}, is it running? ({e})")
        except TimeoutError:
            raise ModelUnavailable(f"The model took longer than {TIMEOUT} seconds")
    try:
        return json.loads(reply["message"]["content"])
    except (KeyError, ValueError):
        raise ModelUnavailable("The model sent back something that wasn't the JSON it was asked for")


def _trim_label(value, text):
    """Small models sometimes copy one word too many: "4471 Date" from "Work Order #: 4471   Date: 11/18".
    If the end of the value is a label with a colon after it on the page, it isn't part of the value."""
    words = value.split()
    for k in range(1, len(words)):
        tail = words[k:]
        if re.search(r"\s+".join(map(re.escape, tail)) + r"\s*:", text) and match_label(" ".join(tail) + ":"):
            return " ".join(words[:k])
    return value


def extract(text, source):
    """Asks the model and checks its answer against the text.
    Gives back (fields, is_work_order, warnings). fields has the same keys as the keyword reader's."""
    raw = ask(text, source)
    trace.note(model_answer=raw, model=MODEL)       # its own answer, before the checks below
    plain, digits = _norm(text), {re.sub(r"\D", "", m) for m in PHONE.findall(text)}
    warnings = []

    def checked(key, label):
        value = str(raw.get(key) or "").strip()
        if value and _norm(value) not in plain:
            warnings.append(f"The AI came up with a {label} that isn't in the PDF ({value}), so I left it out")
            return ""
        return value

    # One line, even if it wrapped on the page: "435-555-\n0182" -> "435-555-0182"
    phone = re.sub(r"\s*-\s*", "-", " ".join(str(raw.get("tenant_phone") or "").split()))
    if phone and re.sub(r"\D", "", phone)[-10:] not in {d[-10:] for d in digits}:
        warnings.append(f"The AI came up with a phone number that isn't in the PDF ({phone}), so I left it out")
        phone = ""

    description = str(raw.get("description") or "").strip()
    words = re.findall(r"[a-z0-9']+", description.lower())
    if words and sum(w.replace("'", "") in plain for w in words) / len(words) < 0.7:
        warnings.append("The AI reworded the description instead of copying it, so compare it to the PDF")

    fields = {
        "num": _trim_label(checked("work_order_number", "work order number"), text),
        "company": checked("company", "company name"),
        "customer": _trim_label(checked("tenant_name", "tenant name"), text),
        "phone": phone,
        "address": address(checked("street_address", "street address"), checked("unit", "unit"), "",
                           checked("city_state_zip", "city/state/zip")),
        "description": description,
        "priority": {"not stated": ""}.get(raw.get("priority"), raw.get("priority") or ""),
    }
    return fields, raw.get("is_work_order", True) is not False, warnings
