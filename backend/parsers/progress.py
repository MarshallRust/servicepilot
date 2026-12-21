"""
Lets the PDF reader say what it's doing, so the browser can show it.

jobs.py sets a callback for the thread that's reading a PDF, and model.py calls note() when
it starts waiting for its turn with the AI and when it gets it. Outside a job (Main.py, the
tests) nobody's listening and note() does nothing.
"""
import threading

_local = threading.local()


def set_callback(fn):
    _local.callback = fn


def note(stage):
    cb = getattr(_local, "callback", None)
    if cb:
        cb(stage)
