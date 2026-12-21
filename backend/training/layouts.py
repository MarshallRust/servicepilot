"""
Turns one made-up job into a PDF that looks like it came from somebody's property management
software, an email, a portal notice, a paper form, and so on. Plus some PDFs that aren't work
orders at all (a lease, an invoice) so the model learns to say so.

record() decides what the job says and how each piece is written. The layout functions only
decide where things go on the page, they never change the words. That way the answer key
(record["truth"]) is always exactly what got printed.
"""
from reportlab.lib.pagesizes import letter, landscape
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

from .fake import PROPERTY_NAMES, STATUSES, VENDOR_NOTES, VENDORS, Fake

LABELS = {
    "num": ["Work Order #", "Work Order No.", "WO #", "W.O. #", "Work Order Number", "Order #", "Ticket #",
            "Ticket No.", "Service Request #", "Request #", "Job #", "Job Number", "Reference #", "Ref #",
            "Task #", "Issue #", "Case #", "Request ID", "Work Order ID", "Ticket ID", "Job ID", "SR #", "Dispatch #"],
    "tenant": ["Tenant", "Tenant Name", "Resident", "Resident Name", "Occupant", "Contact", "Contact Name",
               "Primary Contact", "On-site Contact", "Requested By", "Reported By", "Renter", "Lessee",
               "Point of Contact", "Site Contact", "Name", "Customer", "Homeowner", "Resident(s)", "Tenant(s)"],
    "phone": ["Phone", "Phone Number", "Tenant Phone", "Resident Phone", "Cell", "Mobile", "Contact Phone",
              "Best Number", "Tel", "Home Phone", "Contact #", "Callback Number", "Primary Phone", "Cell Phone"],
    "street": ["Property Address", "Address", "Service Address", "Street Address", "Location", "Property",
               "Job Site", "Site Address", "Unit Address", "Rental Address", "Service Location", "Location of Work"],
    "unit": ["Unit", "Unit #", "Apt", "Apartment #", "Suite", "Unit Number", "Space", "Apt/Unit"],
    "csz": ["City/State/Zip", "City, State, Zip", "City State Zip", "City / ST / Zip"],
    "desc": ["Description", "Description of Problem", "Problem Description", "Issue", "Issue Description",
             "Work Requested", "Work to be Performed", "Work To Be Done", "Details", "Request Details", "Problem",
             "Nature of Request", "Scope of Work", "Repair Requested", "Reported Issue", "Service Needed",
             "What's wrong?", "Summary", "Trouble Reported", "Maintenance Issue", "Job Description", "Subject"],
    "priority": ["Priority", "Priority Level", "Urgency", "Priority/Urgency"],
    "company": ["Management Company", "Property Management Company", "Managed By", "Company", "PM Company", "Client"],
}
TITLES = ["WORK ORDER", "Work Order", "Maintenance Request", "Service Request", "Vendor Work Order", "Repair Order",
          "Job Ticket", "Service Ticket", "Maintenance Work Order", "Work Request", "Maintenance Ticket",
          "Work Order Detail", "Repair Request", "Service Call"]
FONTS = [("Helvetica", "Helvetica-Bold")] * 6 + [("Times-Roman", "Times-Bold")] * 3 + [("Courier", "Courier-Bold")] * 2


def record(f: Fake, kind="work_order"):
    """Everything one PDF will say. kind is work_order, blank (an empty form) or not_work_order."""
    city, st, state_name, zip_code = f.place()
    street = f.street(st)
    unit_bare, unit_inline = f.unit() if f.chance(0.55) else (None, None)
    csz = f.pick([f"{city}, {st} {zip_code}", f"{city}, {st} {zip_code}", f"{city} {st} {zip_code}",
                  f"{city}, {state_name} {zip_code}"])
    company = f.company()
    tenant = f.person()
    category, desc = f.issue()
    prio_target, prio_shown = f.priority()
    office_phone, tenant_phone = f.phone(st), f.phone(st)
    caps = f.chance(0.08)                        # some systems print every value in capitals

    v = {
        "num": f.wo_number() if f.chance(0.88) else None,
        "tenant": tenant if f.chance(0.93) else None,
        "desc": desc,
        "priority": prio_shown if f.chance(0.7) else None,
    }
    v["phone"] = tenant_phone if v["tenant"] and f.chance(0.88) else None
    addr_style = f.pick(["separate", "separate", "one_line", "one_line", "two_lines"])
    if unit_bare and addr_style == "separate" and f.chance(0.75):
        v["street"], v["unit"] = street, unit_bare
    elif unit_bare:
        v["street"], v["unit"] = f"{street}{f.pick([' ', ', '])}{unit_inline}", None
    else:
        v["street"], v["unit"] = street, None
    v["csz"] = csz if f.chance(0.9) else None
    if caps:
        v = {k: (x.upper() if isinstance(x, str) and k != "priority" else x) for k, x in v.items()}
    company_style = f.pick(["header", "header", "header_contact", "header_contact", "labeled", "footer", "none"])
    v["company"] = None if company_style == "none" else company

    labels = {k: f.pick(opts) for k, opts in LABELS.items()}
    if f.chance(0.12):
        labels = {k: x.upper() for k, x in labels.items()}

    pm = f.person()
    vendor = f.pick(VENDORS)
    extras = [("Date Created", f.date()), ("Status", f.pick(STATUSES)), ("Category", category),
              ("Property Manager", pm), ("Office Phone", office_phone), ("Vendor", vendor),
              ("Vendor Phone", f.phone(st)), ("Permission to Enter", f.pick(["Yes", "No", "Yes - call first", "Tenant must be home"])),
              ("Pets", f.pick(["None", "Yes - 1 dog", "Cat", "No pets", "Dog (friendly)"])),
              ("Tenant Email", f.email(tenant)), ("PO #", str(f.r.randint(10000, 999999))),
              ("Property ID", str(f.r.randint(100, 9999))), ("Property Name", f.pick(PROPERTY_NAMES)),
              ("Owner", f.person()), ("Lockbox", f"{f.r.randint(1000, 9999)}"), ("Due Date", f.date()),
              ("Best Time", f.pick(["Mornings", "After 3 PM", "Anytime", "Weekdays 9-5", "Call first"])),
              ("Not to Exceed", f.pick(["$250.00", "$300", "$500.00", "$150"])), ("Entered By", f.person()),
              ("Scheduled", f"{f.date()} {f.time()}"), ("Account #", str(f.r.randint(10000, 99999)))]
    renames = {"Date Created": ["Date", "Created", "Date Reported", "Request Date", "Opened"],
               "Category": ["Category", "Trade", "Type", "Work Type"],
               "Property Manager": ["Property Manager", "Manager", "Assigned PM", "Request Taken By", "Created By"],
               "Office Phone": ["Office Phone", "Office", "Main Office", "Emergency Line", "Fax"],
               "Vendor": ["Vendor", "Assigned To", "Assigned Vendor", "Technician"],
               "Permission to Enter": ["Permission to Enter", "Entry", "OK to Enter", "Entry Permission"]}
    extras = [(f.pick(renames.get(lab, [lab])), val) for lab, val in extras]
    f.r.shuffle(extras)
    extras = extras[:f.r.randint(3, 10)]

    if kind == "blank":
        v = {k: None for k in v}
        extras = [(lab, "") for lab, _ in extras]
    notes = " ".join(f.r.sample(VENDOR_NOTES, f.r.randint(1, 3))) if kind != "blank" and f.chance(0.55) else ""

    truth = {
        "is_work_order": kind != "not_work_order",
        "work_order_number": v["num"] or "",
        "company": (v["company"] or "") if kind == "work_order" else "",
        "tenant_name": v["tenant"] or "",
        "tenant_phone": v["phone"] or "",
        "street_address": v["street"] or "",
        "unit": v["unit"] or "",
        "city_state_zip": v["csz"] or "",
        "description": v["desc"] or "",
        "priority": prio_target if v["priority"] else "not stated",
    }
    if kind == "not_work_order":
        truth = {k: ("not stated" if k == "priority" else "") for k in truth}
        truth["is_work_order"] = False

    return {"kind": kind, "v": v, "labels": labels, "extras": extras, "truth": truth, "notes": notes,
            "company": company, "company_style": company_style, "office_phone": office_phone,
            "office": f"{f.street(st)}, {city}, {st} {zip_code}", "title": f.pick(TITLES), "pm": pm,
            "vendor": vendor, "date": f.date(), "time": f.time(), "domain": f.domain(company),
            "tenant_full": tenant, "street_raw": street, "city": city, "st": st, "zip": zip_code,
            "unit_inline": unit_inline, "category": category, "prio_target": prio_target,
            # how the priority ended up on the page, so make_data can check it survived OCR
            "prio_printed": v["priority"], "prio_pattern": None}


# ---------- drawing ----------

class Doc:
    """A reportlab canvas with a cursor that moves down the page. Anything that would land
    past the bottom margin is skipped and flagged, so make_data can throw the page away."""

    def __init__(self, path, f: Fake, wide=False):
        self.f = f
        self.size = landscape(letter) if wide else letter
        self.c = canvas.Canvas(str(path), pagesize=self.size)
        self.W, self.H = self.size
        self.m = f.r.randint(36, 60)
        self.font, self.bold = f.pick(FONTS)
        self.fs = f.pick([9, 9.5, 10, 10, 10.5, 11])
        self.y = self.H - self.m
        self.overflow = False

    def text(self, x, y, s, size=None, bold=False, font=None, grey=0.0):
        if not s:
            return
        if y < self.m * 0.6:
            self.overflow = True
            return
        self.c.setFillGray(grey)
        self.c.setFont(font or (self.bold if bold else self.font), size or self.fs)
        self.c.drawString(x, y, s)
        self.c.setFillGray(0)

    def width(self, s, size=None, bold=False, font=None):
        return stringWidth(s, font or (self.bold if bold else self.font), size or self.fs)

    def fit(self, x, y, s, width, size=None, bold=False, font=None):
        """One line squeezed into a box: smaller type if it's too wide, like a form does."""
        size = size or self.fs
        w = self.width(s, size, bold, font)
        self.text(x, y, s, size=size if w <= width else max(5.5, size * width / w), bold=bold, font=font)

    def lines(self, s, width, size=None, bold=False, font=None):
        out, cur = [], ""
        for word in (s or "").split():
            trial = f"{cur} {word}".strip()
            if cur and self.width(trial, size, bold, font) > width:
                out.append(cur)
                cur = word
            else:
                cur = trial
        return out + ([cur] if cur else [])

    def wrap(self, x, y, width, s, size=None, bold=False, font=None, leading=None):
        size = size or self.fs
        for line in self.lines(s, width, size, bold, font):
            self.text(x, y, line, size, bold, font)
            y -= leading or size * 1.3
        return y

    def hline(self, x1, x2, y, w=0.6, grey=0.0):
        self.c.setStrokeGray(grey)
        self.c.setLineWidth(w)
        self.c.line(x1, y, x2, y)
        self.c.setStrokeGray(0)

    def box(self, x, y, w, h, fill=None, stroke=True):
        if fill is not None:
            self.c.setFillGray(fill)
        self.c.rect(x, y, w, h, stroke=1 if stroke else 0, fill=1 if fill is not None else 0)
        self.c.setFillGray(0)

    def save(self):
        self.c.showPage()
        self.c.save()


def _fields(rec, keys=("num", "tenant", "phone", "street", "unit", "csz", "priority", "company"), with_extras=True):
    """The (label, value) pairs a form shows, main fields mixed in with the distracting ones."""
    v, labels, f_out = rec["v"], rec["labels"], []
    for k in keys:
        if k == "company" and rec["company_style"] != "labeled":
            continue
        if v.get(k) is not None or rec["kind"] == "blank":
            f_out.append((labels[k], v.get(k) or ""))
    if with_extras:
        f_out += rec["extras"]
    return f_out


def _sep(f):
    return f.pick([":", ":", ":", "", " -"])


def _header(d, rec, title_right=True):
    """Company name (and maybe its office address and phone) at the top, title on the right."""
    f, top = d.f, d.H - d.m
    if rec["company_style"] in ("header", "header_contact"):
        d.text(d.m, top - 6, rec["company"], size=d.fs + f.r.randint(4, 9), bold=True)
        y = top - 22
        if rec["company_style"] == "header_contact":
            d.text(d.m, y, rec["office"], size=d.fs - 1, grey=0.25)
            d.text(d.m, y - 12, f"{f.pick(['Phone', 'Office', 'Tel', 'P'])}: {rec['office_phone']}   {f.pick(['www.', ''])}{rec['domain']}",
                   size=d.fs - 1, grey=0.25)
            y -= 24
    else:
        y = top - 6
    title = rec["title"].upper() if f.chance(0.5) else rec["title"]
    if title_right:
        d.text(d.W - d.m - d.width(title, d.fs + 6, True), top - 6, title, size=d.fs + 6, bold=True)
    else:
        d.text(d.m, y - 8, title, size=d.fs + 5, bold=True)
        y -= 26
    d.y = y - 14
    d.hline(d.m, d.W - d.m, d.y + 8, w=f.pick([0.5, 1, 1.5]))
    d.y -= 6


def _footer(d, rec):
    f = d.f
    bits = []
    if rec["company_style"] == "footer":
        bits.append(rec["company"])
    if f.chance(0.6):
        bits.append(f"Printed {rec['date']} {rec['time']}")
    if f.chance(0.5):
        bits.append("Page 1 of 1")
    if f.chance(0.3):
        bits.append(f.pick(["Thank you for your prompt service.", "Questions? Call the office.",
                            "This work order is confidential.", "Powered by PropertyDesk"]))
    d.text(d.m, d.m * 0.75, "   |   ".join(bits), size=d.fs - 2, grey=0.3)


def _desc_block(d, rec, x=None, width=None, boxed=False):
    """The description with its label, then the vendor instructions under it."""
    f, v = d.f, rec["v"]
    x = x if x is not None else d.m
    width = width or d.W - 2 * d.m
    label = rec["labels"]["desc"]
    d.y -= 6
    if f.chance(0.75):
        d.text(x, d.y, label + _sep(f), bold=True)
        d.y -= d.fs * 1.45
        top = d.y
        d.y = d.wrap(x + (4 if boxed else 0), d.y, width - 8, v["desc"] or "")
        if boxed:
            d.box(x, d.y + d.fs * 0.6, width, top - d.y + d.fs * 0.6)
            d.y -= 4
    else:
        lab = label + ": "
        d.text(x, d.y, lab, bold=True)
        lines = d.lines(v["desc"] or "", width - d.width(lab, bold=True) - 4)
        if lines:
            d.text(x + d.width(lab, bold=True) + 2, d.y, lines[0])
            d.y = d.wrap(x, d.y - d.fs * 1.3, width, " ".join(lines[1:]))
        else:
            d.y -= d.fs * 1.3
    if rec["notes"]:
        d.y -= 8
        d.text(x, d.y, f.pick(["Vendor Instructions", "Instructions", "Special Instructions", "Notes to Vendor",
                               "Access Notes"]) + ":", bold=True)
        d.y = d.wrap(x, d.y - d.fs * 1.4, width, rec["notes"])


# ---------- work order layouts ----------

def kv_two_column(d, rec):
    """Label: value pairs in two columns, like most property management software prints."""
    f = d.f
    _header(d, rec, title_right=f.chance(0.6))
    pairs = _fields(rec)
    if rec["v"]["num"] is not None and f.chance(0.5):     # number up top by the title
        lab = rec["labels"]["num"]
        pairs = [p for p in pairs if p[0] != lab]
        s = f"{lab} {rec['v']['num']}"
        d.text(d.W - d.m - d.width(s, bold=True), d.H - d.m - 22, s, bold=True)
    half = (len(pairs) + 1) // 2
    col_w = (d.W - 2 * d.m) / 2
    lab_w = max(d.width(p[0] + ":", bold=True) for p in pairs) + 6 if pairs else 60
    y0 = d.y
    for col, chunk in enumerate((pairs[:half], pairs[half:])):
        y, x = y0, d.m + col * col_w
        for lab, val in chunk:
            d.text(x, y, lab + ":", bold=True)
            y = d.wrap(x + min(lab_w, col_w * 0.5), y, col_w - min(lab_w, col_w * 0.5) - 10, val)
            if not val:
                y -= d.fs * 1.3
            y -= 3
        d.y = min(d.y, y)
    _desc_block(d, rec, boxed=f.chance(0.4))
    _footer(d, rec)


def grid_table(d, rec):
    """A ruled table with grey label cells."""
    f = d.f
    _header(d, rec, title_right=f.chance(0.5))
    pairs = _fields(rec)
    per_row = f.pick([1, 2, 2])
    tw = d.W - 2 * d.m
    cell = tw / per_row
    lab_w = cell * f.pick([0.35, 0.4, 0.45])
    rh = d.fs * 1.9
    y = d.y
    for i in range(0, len(pairs), per_row):
        if y - rh < d.m:
            d.overflow = True
            break
        for j, (lab, val) in enumerate(pairs[i:i + per_row]):
            x = d.m + j * cell
            d.box(x, y - rh, lab_w, rh, fill=0.88)
            d.box(x + lab_w, y - rh, cell - lab_w, rh)
            d.text(x + 4, y - rh + d.fs * 0.6, lab, size=d.fs - 0.5, bold=f.chance(0.5))
            d.fit(x + lab_w + 4, y - rh + d.fs * 0.6, val, cell - lab_w - 8)
        y -= rh
    d.y = y - 10
    _desc_block(d, rec, boxed=True)
    _footer(d, rec)


def sectioned(d, rec):
    """Sections with headings: property, resident, the request, the vendor."""
    f, v, L = d.f, rec["v"], rec["labels"]
    _header(d, rec, title_right=f.chance(0.5))
    have = dict(_fields(rec, with_extras=False))
    extras = list(rec["extras"])
    sections = [
        (f.pick(["Property Information", "Property", "Location", "Service Location"]),
         [(L[k], have[L[k]]) for k in ("street", "unit", "csz") if L[k] in have]),
        (f.pick(["Resident Information", "Tenant", "Contact Information", "Resident"]),
         [(L[k], have[L[k]]) for k in ("tenant", "phone") if L[k] in have]),
        (f.pick(["Request", "Work Order Details", "Request Information", "Details"]),
         [(L[k], have[L[k]]) for k in ("num", "priority", "company") if L[k] in have] + extras[:len(extras) // 2]),
        (f.pick(["Vendor", "Assignment", "Other"]), extras[len(extras) // 2:]),
    ]
    f.r.shuffle(sections[:3])
    for title, pairs in sections:
        if not pairs:
            continue
        d.text(d.m, d.y, title.upper() if f.chance(0.5) else title, size=d.fs + 1.5, bold=True)
        d.hline(d.m, d.W - d.m, d.y - 4, w=0.4, grey=0.4)
        d.y -= d.fs * 1.9
        for lab, val in pairs:
            d.text(d.m + 8, d.y, f"{lab}{_sep(f)}", bold=f.chance(0.5))
            d.y = d.wrap(d.m + 150, d.y, d.W - 2 * d.m - 160, val) if val else d.y - d.fs * 1.3
            d.y -= 2
        d.y -= 8
    _desc_block(d, rec)
    _footer(d, rec)


def stacked_cards(d, rec):
    """Boxes with a small label on top and the value under it, like a web form printed out."""
    f = d.f
    _header(d, rec, title_right=False)
    pairs = _fields(rec)
    cols = f.pick([2, 3, 3])
    tw = d.W - 2 * d.m
    cw, ch = tw / cols, d.fs * 3.2
    y = d.y
    for i in range(0, len(pairs), cols):
        if y - ch < d.m:
            d.overflow = True
            break
        for j, (lab, val) in enumerate(pairs[i:i + cols]):
            x = d.m + j * cw
            if f.chance(0.7):
                d.box(x + 2, y - ch, cw - 4, ch)
            d.text(x + 6, y - d.fs - 2, lab.upper(), size=d.fs - 2.5, grey=0.35)
            d.fit(x + 6, y - 2 * d.fs - 6, val, cw - 14)
        y -= ch + 4
    d.y = y - 6
    _desc_block(d, rec, boxed=f.chance(0.6))
    _footer(d, rec)


def inline_rows(d, rec):
    """Several label: value pairs packed on each line."""
    f = d.f
    _header(d, rec, title_right=f.chance(0.5))
    pairs = _fields(rec)
    line, x = [], d.m
    for lab, val in pairs:
        s = f"{lab}: {val}"
        w = d.width(s) + 30
        if x + w > d.W - d.m and line:
            d.y -= d.fs * 1.6
            x = d.m
        d.text(x, d.y, f"{lab}:", bold=True)
        d.text(x + d.width(f"{lab}: ", bold=True), d.y, val)
        x += w
        line.append(s)
    d.y -= d.fs * 2.2
    _desc_block(d, rec)
    _footer(d, rec)


def dispatch_dense(d, rec):
    """A crowded dispatch ticket in small print, with a Bill To block that's the office, not the job."""
    f, v, L = d.f, rec["v"], rec["labels"]
    d.fs = f.pick([7.5, 8, 8.5])
    _header(d, rec, title_right=True)
    col = (d.W - 2 * d.m) / 2
    y0 = d.y
    d.text(d.m, d.y, f.pick(["BILL TO", "Bill To", "Invoice To"]), bold=True)
    y = d.y - d.fs * 1.4
    for s in (rec["company"] if v["company"] else "Accounts Payable", rec["office"], rec["office_phone"]):
        d.text(d.m, y, s)
        y -= d.fs * 1.3
    x2 = d.m + col
    d.text(x2, d.y, f.pick(["SERVICE LOCATION", "Job Location", "Service Address", "Ship To / Site"]), bold=True)
    y2 = d.y - d.fs * 1.4
    for k in ("tenant", "street", "unit", "csz", "phone"):
        if v[k]:
            d.text(x2, y2, (f"{L[k]}: " if k in ("unit", "phone") or f.chance(0.3) else "") + v[k])
            y2 -= d.fs * 1.3
    d.y = min(y, y2) - 8
    pairs = [(L["num"], v["num"]) for _ in [0] if v["num"]] + [(L["priority"], v["priority"]) for _ in [0] if v["priority"]]
    pairs += rec["extras"]
    for i in range(0, len(pairs), 3):
        x = d.m
        for lab, val in pairs[i:i + 3]:
            d.text(x, d.y, f"{lab}: {val}")
            x += (d.W - 2 * d.m) / 3
        d.y -= d.fs * 1.4
    _desc_block(d, rec)
    d.y -= 10
    for row in ("Labor  ____ hrs  @  ______", "Materials  ____________", "Trip charge  ________", "TOTAL  ________"):
        d.text(d.m + 10, d.y, row)
        d.y -= d.fs * 1.6
    d.text(d.m, d.y - 6, "Technician signature ____________________   Customer signature ____________________")
    _footer(d, rec)


def commercial(d, rec):
    """A facilities request for a business space, with the business name as a decoy."""
    f, v, L = d.f, rec["v"], rec["labels"]
    rec = dict(rec)
    biz = f.pick(["Rocky Mountain Dental", "Cache Valley Insurance", "Blue Fern Yoga", "Summit Title Co.",
                  "Aggie Tutoring Center", "Bridger Credit Union", "Main Street Bagels", "Canyon Physical Therapy"])
    rec["extras"] = [(f.pick(["Business Name", "Tenant Business", "Suite Occupant"]), biz),
                     (f.pick(["Building", "Bldg"]), f.pick("ABCDE"))] + rec["extras"][:5]
    kv_two_column(d, rec)


def spreadsheet_row(d, rec):
    """One row printed from a spreadsheet or report export: headers across the top, values under them."""
    f, v, L = d.f, rec["v"], rec["labels"]
    d.fs = f.pick([8, 8.5, 9])
    _header(d, rec, title_right=True)
    cols = [(L[k], v[k] or "") for k in ("num", "tenant", "phone", "street", "unit", "csz", "desc", "priority")
            if v[k] is not None or rec["kind"] == "blank"]
    cols += rec["extras"][:2]
    widths = [max(50, min(170, d.width(max([c[1], c[0]], key=len)) + 12)) for c in cols]
    scale = (d.W - 2 * d.m) / sum(widths)
    widths = [w * scale for w in widths]
    x, y = d.m, d.y
    for (lab, _), w in zip(cols, widths):
        d.box(x, y - d.fs * 1.8, w, d.fs * 1.8, fill=0.85)
        size = d.fs if d.width(lab, bold=True) < w - 4 else d.fs * (w - 4) / d.width(lab, bold=True)
        d.text(x + 3, y - d.fs * 1.2, lab, size=size, bold=True)
        x += w
    y -= d.fs * 1.8
    x, low = d.m, y
    for (_, val), w in zip(cols, widths):
        yy = d.wrap(x + 3, y - d.fs * 1.3, w - 6, val)
        low = min(low, yy)
        x += w
    d.y = low - 10
    if rec["notes"]:
        d.text(d.m, d.y, "Notes:", bold=True)
        d.wrap(d.m + 40, d.y, d.W - 2 * d.m - 40, rec["notes"])
    _footer(d, rec)


def paper_form(d, rec):
    """A printed form filled in, values sitting on underlines, priority as checkboxes."""
    f, v, L = d.f, rec["v"], rec["labels"]
    hand = f.pick(["Courier", "Times-Italic", "Helvetica-Oblique"])
    _header(d, rec, title_right=False)
    pairs = [(L[k], v[k] or "") for k in ("num", "tenant", "phone", "street", "unit", "csz")
             if v[k] is not None or rec["kind"] == "blank"] + rec["extras"][:4]
    for lab, val in pairs:
        d.text(d.m, d.y, lab + ":", bold=True)
        x = d.m + d.width(lab + ":", bold=True) + 8
        d.hline(x, d.W - d.m, d.y - 2, w=0.5)
        d.text(x + 4, d.y + 1, val, font=hand, size=d.fs + 1)
        d.y -= d.fs * 2.2
    d.y -= 4
    if v["priority"] is not None or rec["kind"] == "blank":
        d.text(d.m, d.y, L["priority"] + ":", bold=True)
        x = d.m + d.width(L["priority"] + ":", bold=True) + 10
        options = f.pick([["Emergency", "Urgent", "Routine"], ["Low", "Normal", "High", "Urgent"],
                          ["Low", "Medium", "High", "Emergency"]])
        target = rec["prio_target"]
        wanted = {"urgent": ["Emergency", "Urgent"], "high": ["High"], "normal": ["Routine", "Normal", "Medium"], "low": ["Low"]}[target]
        picked = next((o for o in options if o in wanted), None)
        if picked is None:            # this form doesn't have a box for it, so the priority isn't stated
            rec["truth"]["priority"] = "not stated"
        else:                         # only counts if the X next to it can still be read
            rec["prio_pattern"] = r"(?:\[\s*[xX]\s*\]|\b[xX]\b)\s*" + picked
        brackets = f.chance(0.5)
        for o in options:
            mark = "X" if (o == picked and rec["kind"] != "blank") else " "
            if brackets:
                s = f"[{mark}] {o}"
                d.text(x, d.y, s)
                x += d.width(s) + 18
            else:
                d.box(x, d.y - 1, 8, 8)
                if mark == "X":
                    d.text(x + 1.2, d.y, "X", size=8, bold=True)
                d.text(x + 12, d.y, o)
                x += d.width(o) + 30
        d.y -= d.fs * 2.4
        if rec["kind"] != "blank":
            rec["v"] = dict(v, priority=picked)
    d.text(d.m, d.y, L["desc"] + ":", bold=True)
    d.y -= d.fs * 1.6
    written = d.lines(v["desc"] or "", d.W - 2 * d.m - 10, size=d.fs + 1, font=hand)
    written += [""] * max(0, 4 - len(written))          # a form always has a few lines for this
    for line in written:
        d.hline(d.m, d.W - d.m, d.y - 2, w=0.4, grey=0.3)
        d.text(d.m + 4, d.y + 1, line, font=hand, size=d.fs + 1)
        d.y -= d.fs * 2
    if rec["notes"] and f.chance(0.5):
        d.y -= 6
        d.text(d.m, d.y, "Office use only:", bold=True)
        d.wrap(d.m + 90, d.y, d.W - 2 * d.m - 90, rec["notes"])
    d.text(d.m, d.m + 10, "Tenant signature ______________________     Date ____________")
    _footer(d, rec)


def portal_email(d, rec):
    """The email a vendor portal sends when a job gets assigned."""
    f, v, L = d.f, rec["v"], rec["labels"]
    rec["company_style"] = "email"
    portal = f.pick(["VendorHub", "PropertyDesk", "FixFlow", "RentWorks", "MaintainIt", "DoorLoop-style portal"])
    sender = rec["company"] if v["company"] else portal
    num = v["num"] or ""
    y = d.H - d.m
    head = [("From", f"{sender} <noreply@{rec['domain'] if v['company'] else portal.lower().split('-')[0] + '.com'}>"),
            ("Sent", f"{rec['date']} {rec['time']}"), ("To", f"{rec['vendor']} <office@{rec['vendor'].lower().replace(' ', '').replace('.', '').replace('&', '')[:14]}.com>"),
            ("Subject", f"{f.pick(['New work order', 'Work Order Assigned', 'You have a new job', 'Action needed: work order'])}{(' #' + num.lstrip('#')) if num and f.chance(0.7) else ''}")]
    for lab, val in head:
        d.text(d.m, y, f"{lab}:", bold=True)
        d.text(d.m + 60, y, val)
        y -= d.fs * 1.4
    d.hline(d.m, d.W - d.m, y + 4, w=0.4, grey=0.5)
    d.y = y - 14
    d.text(d.m, d.y, f"{f.pick(['Hi', 'Hello', 'Dear'])} {rec['vendor'].split()[0]},")
    d.y -= d.fs * 2
    who = rec["company"] if v["company"] else "Your client"
    d.y = d.wrap(d.m, d.y, d.W - 2 * d.m, f"{who} has {f.pick(['assigned you a new work order', 'sent you a new job', 'requested service at one of their properties'])}. The details are below.")
    d.y -= 10
    pairs = _fields(rec, with_extras=False) + rec["extras"][:3]
    pairs.insert(f.r.randint(0, len(pairs)), (L["desc"], v["desc"]))
    for lab, val in pairs:
        d.text(d.m + 10, d.y, f"{lab}:", bold=True)
        d.y = d.wrap(d.m + 150, d.y, d.W - 2 * d.m - 160, val) - 2
    if rec["notes"]:
        d.y -= 8
        d.y = d.wrap(d.m, d.y, d.W - 2 * d.m, f"Instructions from {who}: {rec['notes']}")
    d.y -= 12
    d.text(d.m, d.y, f"View and accept this work order: https://{portal.lower().split('-')[0]}.example/wo/{f.r.randint(100000, 999999)}", size=d.fs - 1)
    d.y -= d.fs * 3
    footer = "You are receiving this email because you are a vendor for this company. Please do not reply " \
             "to this email, replies are not monitored."
    if v["company"] and f.chance(0.5):
        footer = f"{rec['company']}, {rec['office']}. {footer}"
    d.wrap(d.m, d.y, d.W - 2 * d.m, footer, size=d.fs - 2)


def plain_email(d, rec):
    """A property manager writing a normal email. No labels, just sentences."""
    f, v = d.f, rec["v"]
    rec["company_style"] = "email"
    sender = rec["company"] if v["company"] else rec["pm"]
    addr = f"{f.pick(['maintenance', 'office', 'pm', 'workorders'])}@{rec['domain']}"
    y = d.H - d.m
    subj = f.pick(["Repair needed", "Work order", "Can you take a look?", "Maintenance request", "Job for you"])
    if v["street"]:
        subj += f" - {v['street']}"
    urgent_subject = v["priority"] is not None and rec["prio_target"] == "urgent" and f.chance(0.5)
    if urgent_subject:
        subj = "URGENT: " + subj
        rec["prio_printed"] = "URGENT"
    for lab, val in (("From", f"{sender} <{addr}>"), ("Sent", f"{rec['date']} {rec['time']}"),
                     ("To", rec["vendor"]), ("Subject", subj)):
        d.text(d.m, y, f"{lab}: {val}")
        y -= d.fs * 1.4
    d.y = y - 10
    d.text(d.m, d.y, f"{f.pick(['Hi', 'Hey', 'Hello', 'Good morning'])} {rec['vendor'].split()[0]},")
    d.y -= d.fs * 2

    where = ""
    if v["street"]:
        where = v["street"]
        if v["unit"]:         # written right after the street, so it's part of the street address
            where += f" {rec['unit_inline']}"
            rec["truth"]["street_address"], rec["truth"]["unit"] = where, ""
        if v["csz"]:
            where += f" in {v['csz']}" if f.chance(0.5) else f", {v['csz']}"
    s = []
    s.append(f.pick([f"Can you get out to {where} this week?", f"We have a repair at {where}.",
                     f"Could you swing by {where} when you get a chance?", f"Need you at {where}."]) if where else
             "We have another repair for you.")
    desc = v["desc"]
    lower = desc[0].lower() + desc[1:] if not desc.isupper() else desc
    if v["tenant"]:
        pron = f.pick(["their", "her", "his"])
        if v["phone"]:
            s.append(f.pick([f"The tenant is {v['tenant']} and {pron} number is {v['phone']}.",
                             f"Tenant: {v['tenant']}, {v['phone']}.",
                             f"You can reach the resident, {v['tenant']}, at {v['phone']}."]))
        else:
            s.append(f"The tenant is {v['tenant']}.")
        s.append(f.pick([f"They said {lower}", f"Here's what they told us: {desc}", f"Issue: {desc}"]))
    else:
        s.append(f.pick([f"The issue: {desc}", f"Problem is {lower}", f"{desc}"]))
    if v["num"]:
        s.append(f.pick([f"Our reference number is {v['num']}.", f"Please put work order {v['num']} on your invoice.",
                         f"WO {v['num']} in our system."]))
    if v["priority"] is not None and not urgent_subject:
        p = rec["prio_target"]
        said = {"urgent": f.pick(["This is an emergency, please go today.", f"Priority: {v['priority']}."]),
                "high": f.pick(["High priority, please get to it in the next day or two.", f"Priority: {v['priority']}."]),
                "normal": f.pick([f"Priority is {v['priority'].lower()}.", f"Priority: {v['priority']}."]),
                "low": f.pick(["Low priority, whenever you have time.", f"Priority: {v['priority']}."])}[p]
        s.append(said)
        rec["prio_printed"] = said.rstrip(".")
    elif v["priority"] is None and f.chance(0.35):
        # says what it isn't, which isn't a priority (and isn't urgent)
        s.append(f.pick(["Not an emergency but they'd like it fixed this week.", "Not urgent.",
                         "Not an emergency.", "It's not an emergency, just annoying for them."]))
    if rec["notes"]:
        s.append(rec["notes"])
    body = " ".join(s)
    for para in ([body] if f.chance(0.5) else s):
        d.y = d.wrap(d.m, d.y, d.W - 2 * d.m, para) - 6
    d.y -= 10
    d.text(d.m, d.y, f.pick(["Thanks,", "Thank you!", "Thanks so much,", "-"]))
    d.y -= d.fs * 1.4
    d.text(d.m, d.y, rec["pm"])
    d.y -= d.fs * 1.4
    if v["company"]:
        d.text(d.m, d.y, rec["company"])
        d.y -= d.fs * 1.4
    if f.chance(0.5):             # the office's address, which is not where the job is
        d.text(d.m, d.y, rec["office"])
        d.y -= d.fs * 1.4
    d.text(d.m, d.y, rec["office_phone"])


def text_note(d, rec):
    """A quick note, call log or text message, a few lines long."""
    f, v = d.f, rec["v"]
    rec["company_style"] = "note"
    d.fs = f.pick([10, 11, 12])
    head = f.pick(["Phone message", "Call log", "Text from office", "Voicemail", "Note", "Message"])
    d.text(d.m, d.y, f"{head} - {rec['date']} {rec['time']}", bold=True)
    d.y -= d.fs * 2
    bits = []
    if v["company"]:
        bits.append(f"From {rec['pm']} at {rec['company']}.")
    if v["street"] and v["unit"]:  # written right after the street, so it's part of the street address
        rec["truth"]["street_address"], rec["truth"]["unit"] = f"{v['street']} {rec['unit_inline']}", ""
    loc = " ".join(x for x in (v["street"], v["unit"] and rec["unit_inline"], v["csz"]) if x)
    if v["tenant"]:
        who = v["tenant"]
        if v["phone"]:
            who += f" ({v['phone']})"
        if loc:
            who += f" at {loc}"
        bits.append(who + ":")
    elif loc:
        bits.append(f"{loc}:")
    bits.append(v["desc"])
    if v["num"]:
        bits.append(f"{f.pick(['WO', 'Ticket', 'Ref', 'Job'])} {v['num']}.")
    if v["priority"] is not None:
        bits.append(f"{v['priority']}.")
    elif f.chance(0.3):
        bits.append("Not urgent.")
    if rec["notes"] and f.chance(0.5):
        bits.append(rec["notes"])
    d.y = d.wrap(d.m, d.y, d.W - 2 * d.m, " ".join(bits), leading=d.fs * 1.5)


# ---------- PDFs that aren't work orders ----------

def lease(d, rec):
    f = d.f
    d.text(d.m, d.y, "RESIDENTIAL LEASE AGREEMENT", size=16, bold=True)
    d.y -= 26
    paras = [
        f"This Lease Agreement is made on {rec['date']} between {rec['company']} (\"Landlord\") and {rec['tenant_full']} (\"Tenant\").",
        f"1. PREMISES. Landlord leases to Tenant the residence at {rec['street_raw']}{' ' + rec['unit_inline'] if rec['unit_inline'] else ''}, {rec['city']}, {rec['st']} {rec['zip']}.",
        f"2. TERM. The term begins on {rec['date']} and continues for twelve (12) months.",
        f"3. RENT. Tenant agrees to pay ${f.r.randint(8, 24) * 100}.00 per month, due on the first day of each month.",
        "4. MAINTENANCE AND REPAIRS. Tenant shall keep the premises clean and shall promptly report any needed "
        "repairs to Landlord through the maintenance portal. Tenant is responsible for damage caused by Tenant or guests. "
        "Landlord will make repairs within a reasonable time after notice.",
        f"5. NOTICES. Notices to Landlord may be delivered to {rec['office']} or by phone at {rec['office_phone']}.",
        "6. PETS. No pets without written consent of Landlord.",
        "7. ENTRY. Landlord may enter the premises with 24 hours notice to make repairs or show the unit.",
    ]
    for p in paras[:f.r.randint(5, 8)]:
        d.y = d.wrap(d.m, d.y, d.W - 2 * d.m, p) - 8
    d.y -= 20
    d.text(d.m, d.y, "Landlord: ______________________     Tenant: ______________________")


def invoice(d, rec):
    f, v = d.f, rec["v"]
    kind = f.pick(["INVOICE", "Invoice", "ESTIMATE", "Estimate"])
    d.text(d.m, d.y, rec["vendor"], size=16, bold=True)
    d.text(d.W - d.m - d.width(kind, 18, True), d.y, kind, size=18, bold=True)
    d.y -= 30
    d.text(d.m, d.y, f"{kind.title()} #: {f.r.randint(1000, 9999)}     Date: {rec['date']}")
    d.y -= 20
    d.text(d.m, d.y, "Bill To:", bold=True)
    d.text(d.m + 60, d.y, rec["company"])
    d.text(d.m + 60, d.y - 13, rec["office"])
    d.y -= 34
    d.text(d.m, d.y, "Job Address:", bold=True)
    d.text(d.m + 80, d.y, f"{rec['street_raw']}, {rec['city']}, {rec['st']} {rec['zip']}")
    d.y -= 18
    if f.chance(0.6):
        d.text(d.m, d.y, f"Re: Work Order {f.r.randint(1000, 99999)}")
        d.y -= 18
    d.y -= 6
    total = 0
    for item in f.r.sample(["Labor", "Trip charge", "Replaced faucet cartridge", "Snaked kitchen drain",
                            "Replaced GFCI outlet", "Furnace igniter", "Materials", "Patched drywall"], 3):
        amt = f.r.randint(20, 300)
        total += amt
        d.text(d.m, d.y, item)
        d.text(d.W - d.m - 60, d.y, f"${amt}.00")
        d.y -= 16
    d.hline(d.m, d.W - d.m, d.y + 6)
    d.text(d.W - d.m - 120, d.y - 8, f"TOTAL  ${total}.00", bold=True)
    d.y -= 40
    d.wrap(d.m, d.y, d.W - 2 * d.m, f.pick(["Payment due within 30 days. Thank you for your business!",
                                             "Make checks payable to the company above. Net 15."]))


def rental_application(d, rec):
    f = d.f
    d.text(d.m, d.y, f"{rec['company']}", size=14, bold=True)
    d.text(d.m, d.y - 20, "Rental Application", size=13, bold=True)
    d.y -= 44
    for lab, val in [("Applicant Name", rec["tenant_full"]), ("Phone", f.phone(rec["st"])), ("Email", f.email(rec["tenant_full"])),
                     ("Current Address", f"{f.street(rec['st'])}, {rec['city']}, {rec['st']} {rec['zip']}"),
                     ("Desired Move-in Date", rec["date"]), ("Employer", f.pick(["Utah State University", "Walmart", "ICON", "Self-employed"])),
                     ("Monthly Income", f"${f.r.randint(18, 70) * 100}"), ("Reference", f.person()),
                     ("Reference Phone", f.phone(rec["st"])), ("Property Applying For", rec["street_raw"])]:
        d.text(d.m, d.y, f"{lab}:", bold=True)
        d.text(d.m + 150, d.y, val)
        d.y -= 18
    d.y -= 10
    d.wrap(d.m, d.y, d.W - 2 * d.m, "I certify that the information above is true. I authorize a credit and background check. "
           "Application fee of $40 is non-refundable.")


def newsletter(d, rec):
    f = d.f
    d.text(d.m, d.y, f"{rec['company']} Resident Newsletter", size=15, bold=True)
    d.y -= 30
    for p in f.r.sample([
        "Rent is due on the 1st. Late fees apply after the 5th.",
        "Please submit maintenance requests through the resident portal or call the office. For emergencies like "
        "flooding or no heat, call the after-hours line.",
        f"The pool and clubhouse are open {f.pick(['10 AM to 8 PM', 'until 9 PM'])} through Labor Day.",
        "Furnace filters will be changed next month. Watch for a notice of entry on your door.",
        "Remember to move your car for snow removal on plowing days.",
        f"Welcome to our new maintenance tech, {f.person()}!",
        f"Office hours are Monday to Friday, 9 to 5. Office phone: {rec['office_phone']}."], 5):
        d.y = d.wrap(d.m, d.y, d.W - 2 * d.m, p) - 12


def rent_notice(d, rec):
    f = d.f
    d.text(d.m, d.y, f.pick(["NOTICE OF RENT INCREASE", "NOTICE OF LEASE RENEWAL", "NOTICE TO PAY RENT"]), size=14, bold=True)
    d.y -= 30
    d.text(d.m, d.y, f"Date: {rec['date']}")
    d.text(d.m, d.y - 16, f"To: {rec['tenant_full']}")
    d.text(d.m, d.y - 32, f"{rec['street_raw']}, {rec['city']}, {rec['st']} {rec['zip']}")
    d.y -= 56
    d.y = d.wrap(d.m, d.y, d.W - 2 * d.m, f"This notice is to inform you that starting {rec['date']}, your monthly rent "
                 f"will be ${f.r.randint(9, 25) * 100}.00. All other terms of your lease stay the same. If you have "
                 f"questions, please contact our office at {rec['office_phone']}.") - 20
    d.text(d.m, d.y, rec["pm"])
    d.text(d.m, d.y - 14, rec["company"])


WORK_ORDER_LAYOUTS = {
    "kv_two_column": (kv_two_column, 16), "grid_table": (grid_table, 12), "sectioned": (sectioned, 10),
    "stacked_cards": (stacked_cards, 9), "inline_rows": (inline_rows, 8), "dispatch_dense": (dispatch_dense, 7),
    "commercial": (commercial, 4), "spreadsheet_row": (spreadsheet_row, 6), "paper_form": (paper_form, 9),
    "portal_email": (portal_email, 9), "plain_email": (plain_email, 12), "text_note": (text_note, 6),
}
BLANK_LAYOUTS = ["kv_two_column", "grid_table", "stacked_cards", "paper_form", "sectioned"]
OTHER_LAYOUTS = {"lease": lease, "invoice": invoice, "rental_application": rental_application,
                 "newsletter": newsletter, "rent_notice": rent_notice}
WIDE = {"spreadsheet_row"}
