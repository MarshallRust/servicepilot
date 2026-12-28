"""
The keyword reader. Works on any company's form as long as it labels things.

It looks for labels it knows ("Tenant:", "Unit #", "DESCRIPTION OF REPAIR") and grabs
the value that goes with each one. Forms put the value in one of three places:
    right after the label in the same cell      Tenant: Dana Whitfield
    in the next cell to the right               Tenant name  |  Priya Raman
    underneath it                               RESIDENT NAME
                                                Luis Ortega
so it tries them in that order.

It's strict on purpose. Every value has to look like what it's supposed to be (a phone
has to be a phone, an address has to start with a street number), and it only counts
as a success when it finds an address, a description, and a name or phone. If it can't
do that, or two labels disagree, ok comes back False and the model gets a turn. Wrong
data that looks right is worse than handing it off.
"""
import re

# (field, label, rank). Lower rank wins when two labels for the same field both show up,
# so "Tenant" beats "Requested By". Labels are lowercase with no punctuation at the end.
# Fields starting with _ aren't kept, they're only here so a label like "Request Date"
# or "Property Manager" gets recognized as a label and not read as a value.
_TABLE = """
num        work order number 0 | work order no 0 | work order 0 | w.o. 0 | w/o 0 | wo 1 | ticket 1 | service request 1 | job 2 | order 2 | reference 2 | ref 2 | request 2 | case 2 | confirmation 3
customer   tenant name 0 | tenant 0 | tenants 0 | resident name 0 | resident 0 | residents 0 | occupant name 0 | occupant's name 0 | occupant 0 | lessee 0 | customer name 1 | customer 1 | client name 1 | client 1 | contact name 1 | contact 1 | primary contact 1 | on-site contact 1 | requested by 2 | request by 2 | reported by 2 | requestor 2 | requester 2 | submitted by 2
phone      tenant phone 0 | resident phone 0 | tenant cell 0 | mobile phone 0 | cell phone 0 | mobile 0 | cell 0 | contact phone 1 | client phone 1 | phone number 1 | phone and email 1 | phone/email 1 | phone 1 | telephone 1 | tel 2 | home phone 2 | work phone 3
street     property address 0 | service address 0 | street address 0 | unit address 0 | rental address 0 | site address 0 | job address 0 | job site 1 | address 1 | location 1 | property location 1 | property 2
unit       unit or suite 0 | unit number 0 | unit 0 | apartment number 0 | apartment 0 | apt 0 | suite 0 | ste 1 | space 2
city       city/state/zip 0 | city, state, zip 0 | city state zip 0 | city / state / zip 0 | city/st/zip 0 | city / st / zip 0 | city/zip 0 | city / zip 0 | city, state 0 | city/state 0 | city 0
state      state 0
zip        zip code 0 | zip 0 | postal code 0
desc       description of problem 0 | description of repair 0 | description of work 0 | description of request 0 | description of issue 0 | problem description 0 | issue description 0 | work description 0 | repair description 0 | description 0 | work requested 0 | work to be done 0 | repair requested 0 | nature of request 0 | request details 0 | scope of work 1 | problem 1 | issue 1 | details 2
priority   priority level 0 | priority 0 | urgency 0
company    property management company 0 | management company 0 | company 1 | from 3
_other     date | date reported | date created | date submitted | date received | request date | time | status | assigned to | assigned | vendor | vendor instructions | instructions | special instructions | permission to enter | authorization to enter | entry permission | ok to enter | pets | pets on site | key code | key | lockbox | key, code or lockbox | access | access instructions | email | e-mail | tenant email | resident email | property name | property manager | manager | managed by | request taken by | taken by | category | type | trade | notes | comments | signature | completed | completed by | date completed | cost | estimate | estimated cost | office | fax | owner | owner or landlord | landlord | best time | best time to attend | subject | to | sent | cc | printed | page | amount | total | technician | due date | scheduled | scheduled date | notice given on | occupied or vacant
"""


def _parse_table():
    labels = []
    for line in _TABLE.strip().splitlines():
        field, rest = line.split(None, 1)
        for item in rest.split("|"):
            parts = item.strip().rsplit(" ", 1)
            if len(parts) == 2 and parts[1].isdigit():
                labels.append((field, parts[0], int(parts[1])))
            else:
                labels.append((field, item.strip(), 9))
    # Longest first, so "tenant phone" gets tried before "tenant"
    return sorted(labels, key=lambda l: -len(l[1]))


LABELS = _parse_table()
# These only count as a label with a number marker after them ("Job #", "Request No.").
# Otherwise "Request Date" would be a work order number and "Job" would match everything
NEEDS_MARKER = {"wo", "ticket", "service request", "job", "order", "reference", "ref", "request", "case", "confirmation"}
# "Work Order 3318-1" is the one label that can have its value right after it with no colon
BARE_OK = {"work order"}

MARKER = r"(?:\s*(?:#|no\.?|number|num\.?))"
SEP = r"\s*[:\-–#]\s*"
PHONE = re.compile(r"\(?\b\d{3}\)?[\s.\-]*\d{3}[\s.\-]*\d{4}\b")
STREET = re.compile(r"\b\d{1,6}[A-Za-z]?\s+[A-Za-z0-9]")
BLANK = re.compile(r"^[\s_.\-–]*$|_{3,}")
# A check mark and the word it's next to: [X] Routine, (x) High, ☒ Low, ✓ Normal, X Emergency
CHECKED = r"(?:\[\s*[xX✓✔]\s*\]|\(\s*[xX✓✔]\s*\)|[☒☑✓✔]|(?<![A-Za-z])[xX](?![A-Za-z]))\s*([A-Za-z]+)"
PRIORITY_WORDS = {"emergency": "urgent", "urgent": "urgent", "asap": "urgent", "high": "high",
                  "medium": "normal", "med": "normal", "normal": "normal", "routine": "normal",
                  "standard": "normal", "regular": "normal", "low": "low"}
COMPANY_WORDS = re.compile(r"\b(llc|l\.l\.c|inc|co|company|corp|property|properties|management|realty|rentals?|"
                           r"residential|homes|group|partners|apartments|housing|real estate|associates|pm)\b\.?", re.I)
NOT_COMPANY = re.compile(r"work order|request|form|invoice|receipt|report|detail|printed|page \d", re.I)


def _norm(s):
    return re.sub(r"\s+", " ", s.lower().replace("’", "'")).strip()


def match_label(text):
    """If text starts with a label, gives back (field, label, rank, value). value is
    whatever came after the label in the same segment, "" if nothing. None if it's not a label."""
    t = _norm(text)
    for field, label, rank in LABELS:
        if not t.startswith(label):
            continue
        rest = text[len(label):] if _norm(text[:len(label)]) == label else t[len(label):]
        m = re.match(rf"{MARKER}?{SEP}(.*)$", rest, re.I | re.S) if label not in NEEDS_MARKER \
            else re.match(rf"{MARKER}{SEP}?(.*)$", rest, re.I | re.S)
        if m:
            return field, label, rank, m.group(1).strip()
        if re.fullmatch(rf"{MARKER}?\s*", rest, re.I) and label not in NEEDS_MARKER:
            return field, label, rank, ""      # the whole segment is just the label
        if label in BARE_OK and re.match(r"\s+\S", rest):
            return field, label, rank, rest.strip()
    return None


def _split_mid_labels(seg):
    """Some forms only put a couple of spaces between "Status: Assigned" and "Priority: Normal",
    so they end up in one segment. Cut it wherever another "Label:" starts."""
    text = seg["text"]
    cuts = [0]
    for m in re.finditer(r"(?<=\s)(\S[^:]{0,30}):", text):
        if m.start() > 0 and match_label(text[m.start():]):
            cuts.append(m.start())
    if len(cuts) == 1:
        return [seg]
    width = (seg["x1"] - seg["x0"]) / max(len(text), 1)
    out = []
    for a, b in zip(cuts, cuts[1:] + [len(text)]):
        out.append(dict(seg, text=text[a:b].strip(), x0=seg["x0"] + a * width, x1=seg["x0"] + b * width))
    return out


def _cells(page):
    """Every line's segments, with mid-line labels split out and each one tagged with the label it starts with."""
    rows = []
    for L in page["lines"]:
        segs = [p for s in L["segments"] for p in _split_mid_labels(s)]
        for s in segs:
            s["label"] = match_label(s["text"])
        rows.append(dict(L, segments=segs))
    return rows


def _below(rows, i, seg):
    """The segment right under seg on the next line, if it's lined up with it and isn't a label itself."""
    if i + 1 >= len(rows):
        return None
    nxt = rows[i + 1]
    if nxt["top"] - rows[i]["bottom"] > 2.2 * max(rows[i]["height"], nxt["height"]):
        return None
    for s in nxt["segments"]:
        lined_up = abs(s["x0"] - seg["x0"]) < 12 or (s["x0"] < seg["x1"] and s["x1"] > seg["x0"] and s["x0"] >= seg["x0"] - 12)
        if lined_up and not s["label"]:
            return s
    return None


def _paragraph(rows, i, first, anchor_x, label_x):
    """For the description. Starts with first (may be "") and keeps adding lines underneath
    until it hits a blank gap, another label, or a line that starts too far left."""
    parts = [first] if first else []
    prev_bottom, h = rows[i]["bottom"], rows[i]["height"]
    for row in rows[i + 1:i + 16]:
        # A blank gap means the box ended. Small caps labels are short, so measure against
        # whichever line is taller
        if row["top"] - prev_bottom > max(9.0, 1.6 * max(h, row["height"])):
            break
        if row["segments"][0]["label"]:
            break
        if anchor_x is not None and row["x0"] < min(anchor_x, label_x) - 10:
            break
        if anchor_x is None:
            anchor_x = row["x0"]
        parts.append(row["text"])
        prev_bottom, h = row["bottom"], row["height"]
    return " ".join(parts).strip()


def _clean(field, value):
    """Gives back the value if it looks right for the field, otherwise None."""
    value = re.sub(r"\s+", " ", value).strip(" :#-–|")
    if not value or BLANK.search(value) or match_label(value):
        return None
    if field == "num":
        tok = value.split()[0]
        return tok if re.search(r"\d", tok) and len(tok) <= 24 and not PHONE.fullmatch(tok) else None
    if field == "customer":
        if "@" in value or len(re.findall(r"\d", value)) > 2 or len(value) > 60 or not re.search(r"[A-Za-z]{2}", value):
            return None
        return None if _norm(value) in {"n/a", "na", "none", "vacant", "yes", "no"} else value
    if field == "phone":
        m = PHONE.search(value)
        return m.group(0) if m else None
    if field == "street":
        # "Aspen Grove Townhomes - 77 S 100 W, Hyde Park" -> keep the part with the street number
        for part in re.split(r"\s+[-–]\s+", value):
            if STREET.search(part):
                return part.strip()
        return None
    if field == "unit":
        return value if len(value) <= 14 else None
    if field == "city":
        # Just the city, or the whole "Wellsville, UT 84339" when that's what's on its line
        return value if re.fullmatch(r"[A-Za-z .'-]{2,30}(?:,?\s+[A-Za-z]{2,14}\.?)?(?:,?\s+\d{5}(?:-\d{4})?)?", value) else None
    if field == "state":
        return value if re.fullmatch(r"[A-Za-z .'-]{2,30}", value) else None
    if field == "zip":
        m = re.search(r"\b\d{5}(?:-\d{4})?\b", value)
        return m.group(0) if m else None
    if field == "desc":
        return value if len(value.split()) >= 3 else None
    if field == "priority":
        # A checked box wins: "Emergency  [X] Routine" means routine, not both
        marked = {PRIORITY_WORDS[w.lower()] for w in re.findall(CHECKED, value) if w.lower() in PRIORITY_WORDS}
        if marked:
            return marked.pop() if len(marked) == 1 else None
        found = {PRIORITY_WORDS[w] for w in re.findall(r"[a-z]+", value.lower()) if w in PRIORITY_WORDS}
        # A blank form lists every choice ("Emergency / Urgent / Routine"). That's not an answer
        return found.pop() if len(found) == 1 else None
    if field == "company":
        value = re.sub(r"\s*<[^>]*>", "", value).strip()
        return value if 2 < len(value) <= 70 else None
    return value


def _header_company(page, rows):
    """Most work orders have the company name as the first line at the top of the page."""
    for row in rows:
        if row["top"] > 0.22 * page["height"]:
            break
        text = row["segments"][0]["text"]
        if row["segments"][0]["label"] or NOT_COMPANY.search(text):
            continue
        if COMPANY_WORDS.search(text) and len(text) <= 70:
            return text.strip()
    return None


def address(street, unit="", unit_label="", city="", state="", zip_code=""):
    """Puts the address back into one line the way the form field wants it:
    "418 W 300 S Unit 12B, Logan, UT 84321"."""
    street = (street or "").strip()
    if not street:
        return ""
    head, _, tail = street.partition(",")
    if unit and not re.search(rf"(?<![a-z0-9]){re.escape(_norm(unit))}(?![a-z0-9])", _norm(head)):
        if not re.match(r"(?i)(unit|apt|apartment|suite|ste|#|space|lot)\b", unit):
            word = {"apartment": "Apt", "apartment number": "Apt", "apt": "Apt", "suite": "Suite", "ste": "Suite"}.get(unit_label, "Unit")
            unit = f"{word} {unit}"
        head = f"{head} {unit}"
    out = head + ("," + tail if tail else "")
    rest = " ".join(p for p in [state, zip_code] if p)
    extra = ", ".join(p for p in [city, rest] if p)
    if extra and _norm(city or zip_code) not in _norm(street):
        out = f"{out}, {extra}"
    return re.sub(r"\s+,", ",", re.sub(r"\s+", " ", out)).strip(" ,")


def extract(page):
    """Reads the page. Gives back {"ok", "fields", "problems", "conflicts"}.
    fields has num, company, customer, phone, address, description, priority (any can be "")."""
    rows = _cells(page)
    found = {}      # field -> list of (rank, value, label)
    for i, row in enumerate(rows):
        for j, seg in enumerate(row["segments"]):
            if not seg["label"]:
                continue
            field, label, rank, inline = seg["label"]
            if field.startswith("_"):
                continue
            right = row["segments"][j + 1] if j + 1 < len(row["segments"]) else None
            right = right if right and not right["label"] else None
            if field == "desc":
                if inline:
                    raw = _paragraph(rows, i, inline, seg["x0"], seg["x0"])
                elif right:
                    raw = _paragraph(rows, i, right["text"], right["x0"], seg["x0"])
                else:
                    raw = _paragraph(rows, i, "", None, seg["x0"])
            elif field == "priority" and (inline or right):
                # the whole rest of the line, so a checkbox further along isn't missed
                rest = [inline] if inline else []
                for nxt in row["segments"][j + 1:]:
                    if nxt["label"]:
                        break
                    rest.append(nxt["text"])
                raw = "   ".join(rest)
            else:
                below = _below(rows, i, seg) if not inline and not right else None
                raw = inline or (right["text"] if right else "") or (below["text"] if below else "")
            if field == "phone" and not PHONE.search(raw or "") and right:
                raw = right["text"]
            value = _clean(field, raw or "")
            if value:
                found.setdefault(field, []).append((rank, value, label))

    problems, conflicts, picked, labels_used = [], [], {}, {}
    for field, cands in found.items():
        best = min(r for r, _, _ in cands)
        values = {_norm(v): (v, lab) for r, v, lab in cands if r == best}
        if len(values) > 1 and field in ("num", "customer", "phone", "street", "desc"):
            problems.append(f"two different {field} values: " + " / ".join(v for v, _ in values.values()))
            conflicts.append({"street": "address", "desc": "description"}.get(field, field))
        v, lab = next(iter(values.values()))
        picked[field], labels_used[field] = v, lab

    company = picked.get("company") or _header_company(page, rows) or ""
    fields = {
        "num": picked.get("num", ""),
        "company": company,
        "customer": picked.get("customer", ""),
        "phone": picked.get("phone", ""),
        "address": address(picked.get("street", ""), picked.get("unit", ""), labels_used.get("unit", ""),
                           picked.get("city", ""), picked.get("state", ""), picked.get("zip", "")),
        "description": picked.get("desc", ""),
        "priority": picked.get("priority", ""),
    }
    if not fields["address"]:
        problems.append("no address")
    if not fields["description"]:
        problems.append("no description")
    if not fields["customer"] and not fields["phone"]:
        problems.append("no tenant name or phone")
    return {"ok": not problems, "fields": fields, "problems": problems, "conflicts": conflicts}
