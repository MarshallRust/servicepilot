"""
Turns what the parser read off a Catalyst PDF into a ServicePilot work order.

The parser gives back Catalyst's labels ("W.O. #", "Location", a contacts table).
The app wants { num, customer, phone, address, description, priority }, same as a
work order typed in by hand. This is the only place that knows how one becomes the other,
so if another company shows up they get their own mapper and the app doesn't change.
"""
import re

# Catalyst's priority -> mine. Lowercase so "Med" and "MED" both work
PRIORITIES = {
    "low": "low",
    "med": "normal",
    "medium": "normal",
    "normal": "normal",
    "high": "high",
    "urgent": "urgent",
    "emergency": "urgent",
}


def _address(location):
    """Location comes in like:
        Portfolio: RAYMOND,JEFF
        Building:
        944 N 700 E Apt 4 , Logan ,
        UT 84321-6141
    The Portfolio and Building lines are Catalyst's bookkeeping, so drop those and put
    the rest on one line: "944 N 700 E Apt 4, Logan, UT 84321-6141"."""
    lines = [ln for ln in location.splitlines()
             if ln.strip() and not re.match(r"\s*(portfolio|building)\s*:", ln, re.I)]
    address = " ".join(lines)
    address = re.sub(r"\s+,", ",", address)       # "Logan ," -> "Logan,"
    address = re.sub(r",(?=\S)", ", ", address)   # "Logan,UT" -> "Logan, UT"
    address = re.sub(r"\s+", " ", address)
    return address.strip(" ,")


def _customer(fields, contacts, warnings):
    """The Primary contact on the lease. If there isn't one, the first contact.
    If there's no contacts table at all, whoever put in the request. If there's nobody
    there either, the owner from the Portfolio line (20039 is like that, it's the
    owner who wants the work done).
    Gives back the contact row too (or None) so the phone can come from the same person."""
    primary = next((c for c in contacts if c.get("Role", "").strip().lower() == "primary"), None)
    contact = primary or (contacts[0] if contacts else None)
    if contact and contact.get("Name"):
        return contact["Name"], contact
    if fields.get("Request By"):
        warnings.append("No contacts on the lease, used Request By for the customer")
        return fields["Request By"], None
    owner = re.search(r"portfolio\s*:\s*(.+)", fields.get("Location", ""), re.I)
    if owner:
        warnings.append("No contacts or Request By, used the owner from the Portfolio line for the customer")
        return owner.group(1).strip(), None
    warnings.append("Couldn't find a customer name")
    return "", None


def _phone(fields, contact):
    """Mobile first since that's who you can text, then home, then work.
    Tries the contact's numbers first and the ones in the top grid after."""
    options = []
    if contact:
        options += [contact.get("Mobile"), contact.get("Home Phone"), contact.get("Work Phone")]
    options += [fields.get("Mobile Phone"), fields.get("Home Phone"), fields.get("Work Phone")]
    return next((p.strip() for p in options if p and p.strip()), "")


def _description(text):
    """The PDF breaks the description into lines wherever it ran out of room, not where
    the person hit enter ("find the correct" / "breaker"), so put it back into one paragraph."""
    return re.sub(r"\s*\n\s*", " ", text).strip()


def _priority(value, warnings):
    """Catalyst's priority as one of mine. Anything I haven't seen before ends up normal
    with a warning so I know to add it to PRIORITIES."""
    key = value.strip().lower()
    if key in PRIORITIES:
        return PRIORITIES[key]
    if key:
        warnings.append(f"Didn't recognize priority '{value.strip()}', set it to normal")
    return "normal"


def to_work_order(result):
    """Takes what parse_work_order gave back and returns (work_order, warnings).
    The warnings are the parser's plus anything that came up here."""
    fields, contacts = result["fields"], result["contacts"]
    warnings = list(result["warnings"])
    customer, contact = _customer(fields, contacts, warnings)
    work_order = {
        # Catalyst's own number, so it matches what's on their paperwork
        "num": fields.get("W.O. #", "").strip(),
        "company": "Catalyst Property Management",
        "customer": customer,
        "phone": _phone(fields, contact),
        "address": _address(fields.get("Location", "")),
        "description": _description(fields.get("Description", "")),
        "priority": _priority(fields.get("Priority", ""), warnings),
    }
    if not work_order["num"]:
        warnings.append("Couldn't find the W.O. #")
    return work_order, warnings
