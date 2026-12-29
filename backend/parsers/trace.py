"""
Lets the PDF reader hand back what it saw along the way (the page text, the AI model's own
answer) without changing what parse_work_order gives back.

jobs.py turns it on for the thread that's reading a PDF and keeps what got noted (reads.py),
so once someone saves the work order it filled in, the PDF can become a real test or training
example for the reader. Outside a job (Main.py, the tests, the scorecards) nobody's recording
and note() does nothing.
"""
import threading

_local = threading.local()


def start():
    _local.notes = {}


def note(**things):
    notes = getattr(_local, "notes", None)
    if notes is not None:
        notes.update(things)


def finish():
    """Stops recording and gives back what got noted (an empty dict if nothing was)."""
    notes = getattr(_local, "notes", None)
    _local.notes = None
    return notes or {}
