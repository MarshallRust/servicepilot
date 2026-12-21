"""
Work order PDF readers. Everything else in the app should just call parse_work_order.

It tries, in order:
  1. Catalyst's reader, if the PDF is one of theirs. It's measured to their exact form,
     so it's the most accurate one there is for Catalyst, and it's instant
  2. The general reader in general/, for any other company. Keywords first, then a
     small model running on the server if the keywords aren't enough

Gives back:
    {"workOrder": {num, company, customer, phone, address, description, priority},
     "warnings": [...],                              anything worth double checking
     "method":   "catalyst", "keywords" or "model",  which reader did it
     "source":   "text" or "ocr"}                    whether it was a scan

Raises NotAWorkOrder if there's nothing to fill in, and ModelUnavailable if it needed
the model and the model isn't running.
"""
from . import catalyst
from .catalyst.mapper import to_work_order
from .general import NotAWorkOrder, read as read_general
from .general.model import ModelUnavailable

__all__ = ["parse_work_order", "NotAWorkOrder", "ModelUnavailable"]


def parse_work_order(path):
    if catalyst.detect(path):
        try:
            raw = catalyst.parse(path)
        except ValueError:
            raw = None        # a scan without Catalyst's black bar, so it's from somebody else
        if raw and catalyst.looks_right(raw):
            work_order, warnings = to_work_order(raw)
            return {"workOrder": work_order, "warnings": warnings, "method": "catalyst", "source": raw["source"]}
    return read_general(path)
