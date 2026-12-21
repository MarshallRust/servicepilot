"""
Work order PDF readers, one for each property management company.

Catalyst is the only one right now. When there's a second company, it gets its own
folder next to catalyst/ and parse_work_order will have to figure out which one a PDF
is from first (something on the page, who emailed it, etc).

Everything else in the app should just call parse_work_order.
"""
from .catalyst import parse as parse_work_order

__all__ = ["parse_work_order"]
