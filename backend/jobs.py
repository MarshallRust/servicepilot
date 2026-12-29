"""
Reads uploaded PDFs in the background, so nobody's browser sits there waiting on a slow one.

    upload  ->  a job id comes back right away
    browser ->  asks how it's going every couple seconds, and fills in the form when it's done

Two PDFs can be read at the same time, since OCR and the keyword reader only take a few
seconds. Only one at a time gets the AI model though (model.py makes the others wait their
turn), because the laptop's CPU can only really run it once anyway. The browser gets told
where it is in line the whole time.

Jobs only live in memory. If the server restarts, the ones in progress are gone and the
browser says to upload it again. Finished results get thrown away 10 minutes after they're
done, since they have tenant info in them.

Every read also gets saved through reads.py (the page text and what the reader filled in),
and the browser gets a readId to send back when the work order is saved. That's how fixes
people make become test and training examples for the reader.
"""
import logging
import os
import secrets
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import reads
from parsers import ModelUnavailable, NotAWorkOrder, parse_work_order, progress, trace

log = logging.getLogger("servicepilot.jobs")

WORKERS = 2
MAX_WAITING = 20          # for the whole server. Past this, uploads get turned away for a bit
MAX_PER_USER = 5
KEEP_FOR = 10 * 60        # seconds a finished job sticks around for the browser to pick up

_jobs = {}
_lock = threading.Lock()
_pool = ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="pdf")


class Busy(Exception):
    """Too many PDFs waiting already."""


def _tidy():
    """Drops finished jobs nobody picked up. Called with _lock held."""
    cutoff = time.time() - KEEP_FOR
    for jid in [j["id"] for j in _jobs.values() if j["finished"] and j["finished"] < cutoff]:
        del _jobs[jid]


def submit(data, filename, user_id, org_id):
    """Saves the PDF to a temp file and puts it in line. Gives back the job id."""
    with _lock:
        _tidy()
        open_jobs = [j for j in _jobs.values() if not j["finished"]]
        if len(open_jobs) >= MAX_WAITING:
            raise Busy("The server's busy reading other PDFs. Try again in a minute")
        if sum(j["user_id"] == user_id for j in open_jobs) >= MAX_PER_USER:
            raise Busy("You've already got a few PDFs being read. Wait for those first")
        fd, path = tempfile.mkstemp(suffix=".pdf")
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        job = {"id": secrets.token_urlsafe(16), "user_id": user_id, "org_id": org_id, "name": filename,
               "status": "waiting", "created": time.time(), "started": None, "finished": None,
               "result": None, "error": None, "code": None, "read_id": None}
        _jobs[job["id"]] = job
    _pool.submit(_run, job["id"], path)
    return job["id"]


def _set(jid, **changes):
    with _lock:
        if jid in _jobs:
            _jobs[jid].update(changes)


def _keep(jid, outcome, result=None):
    """Saves the read (reads.py) and gives back its readId."""
    with _lock:
        job = dict(_jobs.get(jid) or {})
    if not job:
        return None
    return reads.record(job["org_id"], job["user_id"], job["name"], outcome, result, trace.finish())


def _run(jid, path):
    started = time.time()
    _set(jid, status="reading", started=started)
    progress.set_callback(lambda stage: _set(jid, status=stage))
    trace.start()
    try:
        result = parse_work_order(path)
        read_id = _keep(jid, "read", result)
        if read_id:
            result = {**result, "readId": read_id}
        _set(jid, status="done", result=result, finished=time.time())
        log.info("pdf job: %s (%s) in %.1fs, %d warnings", result["method"], result["source"],
                 time.time() - started, len(result["warnings"]))
    except ModelUnavailable as e:
        log.warning("pdf needed the model but it's unavailable: %s", e)
        # The details (Ollama's address, the raw error) stay in the server log, not the browser
        _set(jid, status="failed", code=503, finished=time.time(), read_id=_keep(jid, "model_unavailable"),
             error="This one needs the AI reader, and it isn't available on the server right now. Fill it in by hand for now")
    except ValueError as e:
        # NotAWorkOrder, or a PDF that's broken. If someone makes a work order from it anyway,
        # the reader was wrong and that's worth learning from too
        outcome = "not_a_work_order" if isinstance(e, NotAWorkOrder) else "failed"
        _set(jid, status="failed", code=422, error=str(e), finished=time.time(), read_id=_keep(jid, outcome))
    except Exception:
        log.exception("pdf reader crashed")
        _set(jid, status="failed", code=422, error="Couldn't read that PDF. Fill this one in by hand", finished=time.time(),
             read_id=_keep(jid, "failed"))
    finally:
        trace.finish()
        progress.set_callback(None)
        try:
            os.unlink(path)          # the PDF has tenant info in it, so it doesn't stay on disk
        except OSError:
            pass


def get(jid, user_id):
    """How a job's going, or None if it doesn't exist or isn't this person's.
    ahead is how many PDFs it's waiting behind before it gets started. aiAhead is how many
    are ahead of it for the AI model, when that's what it's waiting on."""
    with _lock:
        job = _jobs.get(jid)
        if not job or job["user_id"] != user_id:
            return None
        earlier = [j for j in _jobs.values() if j["created"] < job["created"] and not j["finished"]]
        out = {"status": job["status"], "name": job["name"],
               "ahead": len(earlier) if job["status"] == "waiting" else 0,
               "aiAhead": sum(j["status"] in ("waiting_for_ai", "ai") for j in earlier) if job["status"] == "waiting_for_ai" else 0}
        if job["status"] == "done":
            out["result"] = job["result"]
        if job["status"] == "failed":
            out["error"], out["code"] = job["error"], job["code"]
            if job["read_id"]:
                out["readId"] = job["read_id"]
        return out
