"""
The general reader, for work orders from any company.

It tries two things in order:
  1. keywords.py finds labels like "Tenant:" and grabs their values. Instant, and it
     works on any form that labels its fields
  2. model.py hands the page text to a small model running on the server. Slower (could
     be a minute on the Linux laptop) but it can read anything, even a plain email

The model only runs when the keyword reader can't find an address, a description, and
a name or phone, or finds two different answers for one of them.
"""
from .. import page as pages
from .. import trace
from . import keywords, model
from .model import ModelUnavailable

PRIORITIES = {"low", "normal", "high", "urgent"}
MISSING = {
    "num": "Couldn't find a work order number",
    "company": "Couldn't tell which company sent this",
    "customer": "Couldn't find the tenant's name",
    "address": "Couldn't find the address",
    "description": "Couldn't find a description of the work",
}


class NotAWorkOrder(ValueError):
    """The PDF isn't a work order (a lease, a blank form), so there's nothing to fill in."""


def _read_page(page):
    """Gives back (fields, method, warnings)."""
    kw = keywords.extract(page)
    if kw["ok"]:
        return kw["fields"], "keywords", []

    try:
        fields, is_work_order, warnings = model.extract(pages.layout_text(page), page["source"])
    except ModelUnavailable as e:
        # Without the model, whatever the keyword reader was sure of is still better than nothing
        found = [k for k in ("customer", "phone", "address", "description") if kw["fields"][k]]
        if not found:
            raise
        return kw["fields"], "keywords", [f"{e}. So this is only the part the keyword reader could find, check every field"]

    if not is_work_order:
        raise NotAWorkOrder("That doesn't look like a work order")
    # Anything the model left blank but the keyword reader found (and wasn't unsure about) gets filled in
    for k, v in kw["fields"].items():
        if v and not fields.get(k) and k not in kw["conflicts"]:
            fields[k] = v
    return fields, "model", [f"Read by the AI model ({model.MODEL}), so check every field against the PDF"] + warnings


def read(path):
    """Reads any work order PDF. Gives back the same shape as parsers.parse_work_order."""
    page = pages.load(path)
    # The page exactly as the model sees it, so a corrected work order can be trained on later
    trace.note(page_text=pages.layout_text(page), source=page["source"])
    fields, method, warnings = _read_page(page)
    if not any(fields.get(k) for k in ("customer", "phone", "address", "description")):
        raise NotAWorkOrder("Couldn't find any work order info in that PDF")

    warnings += [msg for k, msg in MISSING.items() if not fields.get(k)]
    priority = fields.get("priority") or ""
    if priority not in PRIORITIES:
        warnings.append("No priority on it, set it to normal")
        priority = "normal"
    if page["n_pages"] > 1:
        warnings.append(f"PDF has {page['n_pages']} pages; only page 1 was read")

    work_order = {k: fields.get(k, "") for k in ("num", "company", "customer", "phone", "address", "description")}
    work_order["priority"] = priority
    return {"workOrder": work_order, "warnings": warnings, "method": method, "source": page["source"]}
