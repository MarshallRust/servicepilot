"""
Makes the fake work orders in tests/fixtures/ that test the general reader.

Every company, person, address and phone number in here is made up. Phone numbers
are all 555-01xx, which are reserved for fake numbers. The layouts are copied from
blank work order templates I found online, so the reader gets tested on more than
Catalyst's form:

    inline_form       "Tenant: ____  Unit #: ____" on one line, like most printable forms
    header_rows       labels in a row across the top of each box, values underneath
    sectioned_table   numbered sections, label column on the left and values on the right
    vendor_portal     the kind of printout a property management app sends a vendor
    email_note        a plain email with no labels at all. Only the model can read this one
    blank_template    a form with nothing filled in. Should never come back as a work order
    *_scan            the same PDFs printed, tilted and scanned, so they go through OCR

expected.json has the right answers, and "keywords": true for the ones the keyword
reader should handle by itself (false means it should hand them to the model).

Needs reportlab, which is only for this script, not the app:
    pip install reportlab
    python -m tests.make_fixtures
"""
import io
import json
import random
from pathlib import Path

from pdf2image import convert_from_bytes
from PIL import Image, ImageFilter
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

OUT = Path(__file__).parent / "fixtures"
W, H = letter


def _wrap(c, text, x, y, width, font="Helvetica", size=10, leading=13):
    """Draws text wrapped to width, top line at y. Gives back the y under the last line."""
    words, line = text.split(), ""
    for word in words:
        if c.stringWidth(line + " " + word, font, size) > width and line:
            c.drawString(x, y, line)
            y -= leading
            line = word
        else:
            line = (line + " " + word).strip()
    if line:
        c.drawString(x, y, line)
        y -= leading
    return y


def inline_form(c):
    c.setFont("Helvetica-Bold", 16)
    c.drawString(72, H - 72, "Pinecrest Rentals LLC")
    c.setFont("Helvetica", 9)
    c.drawString(72, H - 86, "220 N Main St, Smithfield, UT 84335  |  Office (435) 555-0100")
    c.setFont("Helvetica-Bold", 13)
    c.drawString(72, H - 120, "Maintenance Request")
    c.setFont("Helvetica", 10)
    rows = [
        ("Work Order #: 4471", "Date: 11/18/2026"),
        ("Tenant: Dana Whitfield", "Unit #: 12B"),
        ("Property: 418 W 300 S, Logan, UT 84321", ""),
        ("Phone: (435) 555-0148", "Email: dana.w@example.com"),
        ("Priority: Routine", "Permission to Enter: Yes"),
    ]
    y = H - 150
    for left, right in rows:
        c.drawString(72, y, left)
        c.drawString(340, y, right)
        c.line(72, y - 4, W - 72, y - 4)
        y -= 24
    c.drawString(72, y - 6, "Description of Problem:")
    _wrap(c, "Bathroom sink drains really slow and the stopper is stuck in the down position. "
             "Tenant tried a plunger. Also the towel bar by the shower pulled out of the drywall.",
          72, y - 22, W - 144)
    c.setFont("Helvetica", 8)
    c.drawString(72, 60, "Pinecrest Rentals LLC - please call the office with any questions before starting work.")


def header_rows(c):
    c.setFont("Helvetica-Bold", 15)
    c.drawString(72, H - 66, "Ironwood Residential")
    c.setFont("Helvetica", 12)
    c.drawString(72, H - 84, "Apartment Repair Request")
    grid = [
        [("PROPERTY NAME", "Maple Court Apartments"), ("DATE", "12/02/2026"), ("TIME", "9:30 AM")],
        [("STREET ADDRESS", "1550 N 400 E"), ("APARTMENT #", "7"), ("WORK ORDER #", "MC-20931")],
        [("CITY", "Logan"), ("STATE", "UT"), ("ZIP", "84341")],
        [("RESIDENT NAME", "Luis Ortega"), ("PHONE", "435-555-0177"), ("PRIORITY", "Urgent")],
    ]
    cols = [72, 300, 420, W - 72]
    y = H - 110
    for row in grid:
        c.rect(72, y - 40, W - 144, 40)
        for (label, value), x0, x1 in zip(row, cols, cols[1:]):
            c.line(x0, y, x0, y - 40)
            c.setFont("Helvetica-Bold", 7)
            c.drawString(x0 + 4, y - 10, label)
            c.setFont("Helvetica", 11)
            c.drawString(x0 + 4, y - 30, value)
        y -= 40
    c.rect(72, y - 120, W - 144, 120)
    c.setFont("Helvetica-Bold", 7)
    c.drawString(76, y - 10, "DESCRIPTION OF REPAIR")
    c.setFont("Helvetica", 11)
    _wrap(c, "No heat in the unit since last night. Thermostat screen is blank even with new batteries. "
             "Resident has a space heater going for now.", 76, y - 28, W - 160, size=11, leading=14)
    y -= 140
    c.setFont("Helvetica-Bold", 7)
    c.drawString(72, y, "REQUEST TAKEN BY")
    c.setFont("Helvetica", 11)
    c.drawString(72, y - 16, "Brooke Sorensen")


def sectioned_table(c):
    c.setFont("Helvetica-Bold", 16)
    c.drawString(72, H - 70, "Juniper Ridge Property Co.")
    c.setFont("Helvetica", 9)
    c.drawString(72, H - 84, "Office (435) 555-0100  |  service@juniperridge.example")
    c.setFont("Helvetica-Bold", 13)
    c.drawString(72, H - 112, "Property Management Work Order")
    sections = [
        ("1. Work order details", [
            ("Work order number", "JR-0582"),
            ("Date reported", "11/30/2026"),
            ("Priority", "High"),
            ("Property address", "92 E Center St, Providence, UT 84332"),
            ("Unit or suite", "Suite 3"),
            ("Property manager", "Kelsey Moran"),
        ]),
        ("2. Tenant and access", [
            ("Tenant name", "Priya Raman"),
            ("Phone and email", "(435) 555-0163 / priya.r@example.com"),
            ("Key, code or lockbox", "Lockbox 4417"),
            ("Pets on site", "One cat"),
        ]),
        ("3. The problem", [
            ("Description", "Garbage disposal hums but doesn't spin. Tenant thinks a fork went down it."),
        ]),
    ]
    y = H - 140
    for title, rows in sections:
        c.setFont("Helvetica-Bold", 11)
        c.drawString(72, y, title)
        y -= 8
        for label, value in rows:
            c.setFillGray(0.92)
            c.rect(72, y - 22, 150, 22, fill=1, stroke=1)
            c.setFillGray(1)
            c.rect(222, y - 22, W - 72 - 222, 22, fill=1, stroke=1)
            c.setFillGray(0)
            c.setFont("Helvetica", 9)
            c.drawString(76, y - 15, label)
            c.setFont("Helvetica", 10)
            c.drawString(226, y - 15, value)
            y -= 22
        y -= 18


def vendor_portal(c):
    c.setFont("Helvetica-Bold", 14)
    c.drawString(72, H - 66, "Bear Lake Property Management")
    c.setFont("Helvetica", 9)
    c.drawString(72, H - 80, "Vendor Work Order  -  printed 12/08/2026 4:12 PM")
    c.setFont("Helvetica-Bold", 18)
    c.drawString(72, H - 116, "Work Order 3318-1")
    c.setFont("Helvetica", 10)
    c.drawString(72, H - 134, "Assigned to: Rust Handyman Services     Status: Assigned     Priority: Normal")
    y = H - 170
    items = [
        ("Property", "Aspen Grove Townhomes - 77 S 100 W, Hyde Park, UT 84318"),
        ("Unit", "4"),
        ("Resident", "Tom & Ellen Vasquez"),
        ("Resident Phone", "(435) 555-0191"),
        ("Issue", "Front door deadbolt sticks and you have to pull the door in hard to get it to lock. "
                  "Weatherstripping at the bottom is torn too."),
        ("Vendor Instructions", "Call resident before arriving. Do not go over $250 without approval."),
    ]
    for label, value in items:
        c.setFont("Helvetica-Bold", 10)
        c.drawString(72, y, label + ":")
        c.setFont("Helvetica", 10)
        y = _wrap(c, value, 190, y, W - 190 - 72) - 8


def email_note(c):
    c.setFont("Helvetica", 10)
    lines = [
        "From: Sage Hollow Property Management <maintenance@sagehollow.example>",
        "Sent: Monday, December 14, 2026 8:47 AM",
        "To: Marshall Rust",
        "Subject: Disposal jammed - 412 Oak St B",
    ]
    y = H - 72
    for ln in lines:
        c.drawString(72, y, ln)
        y -= 14
    y -= 14
    for para in [
        "Hi Marshall,",
        "Can you get out to 412 Oak St unit B in North Logan sometime this week? The tenant is Maria Feld "
        "and her cell is 435-555-0142. She says the garbage disposal is jammed and there's a burning smell "
        "when she flips the switch. She's home after 3 most days.",
        "Our reference number for this one is SH-7710. Not an emergency but she'd like it fixed before the weekend.",
        "Thanks,",
        "Jenna",
        "Sage Hollow Property Management",
    ]:
        y = _wrap(c, para, 72, y, W - 144) - 8


def blank_template(c):
    c.setFont("Helvetica-Bold", 14)
    c.drawString(72, H - 72, "Landlord Maintenance Request")
    c.setFont("Helvetica", 11)
    y = H - 110
    for ln in ["Property: ______________________________   No. ______________",
               "Tenant: ________________________________   Request Date: ______________",
               "Phone: _________________________________   Unit #: ______________",
               "Priority:  Emergency  /  Urgent  /  Routine",
               "Description of Problem:",
               "______________________________________________________________",
               "______________________________________________________________"]:
        c.drawString(72, y, ln)
        y -= 26


EXPECTED = {
    "inline_form": {"keywords": True, "num": "4471", "company": "Pinecrest Rentals LLC",
                    "customer": "Dana Whitfield", "phone": "(435) 555-0148",
                    "address": "418 W 300 S Unit 12B, Logan, UT 84321",
                    "description": "Bathroom sink drains really slow", "priority": "normal"},
    "header_rows": {"keywords": True, "num": "MC-20931", "company": "Ironwood Residential",
                    "customer": "Luis Ortega", "phone": "435-555-0177",
                    "address": "1550 N 400 E Apt 7, Logan, UT 84341",
                    "description": "No heat in the unit since last night", "priority": "urgent"},
    "sectioned_table": {"keywords": True, "num": "JR-0582", "company": "Juniper Ridge Property Co.",
                        "customer": "Priya Raman", "phone": "(435) 555-0163",
                        "address": "92 E Center St Suite 3, Providence, UT 84332",
                        "description": "Garbage disposal hums but doesn't spin", "priority": "high"},
    "vendor_portal": {"keywords": True, "num": "3318-1", "company": "Bear Lake Property Management",
                      "customer": "Tom & Ellen Vasquez", "phone": "(435) 555-0191",
                      "address": "77 S 100 W Unit 4, Hyde Park, UT 84318",
                      "description": "Front door deadbolt sticks", "priority": "normal"},
    "email_note": {"keywords": False, "num": "SH-7710", "company": "Sage Hollow Property Management",
                   "customer": "Maria Feld", "phone": "435-555-0142",
                   "address": "412 Oak St unit B, North Logan",
                   "description": "garbage disposal is jammed", "priority": "normal"},
    "blank_template": {"keywords": False, "blank": True},
}
SCANS = ["inline_form", "header_rows"]


def _scan(pdf_bytes, seed):
    """Prints the page, tilts it a little, makes it grey and a bit blurry, and saves it
    as a picture-only PDF, the way it'd come off a cheap scanner."""
    rnd = random.Random(seed)
    img = convert_from_bytes(pdf_bytes, dpi=200)[0].convert("L")
    img = img.rotate(rnd.uniform(-1.5, 1.5), resample=Image.BICUBIC, fillcolor=255, expand=False)
    img = img.filter(ImageFilter.GaussianBlur(0.6)).point(lambda v: min(255, int(v * 0.93 + 12)))
    out = io.BytesIO()
    img.save(out, "PDF", resolution=200)
    return out.getvalue()


def main():
    OUT.mkdir(exist_ok=True)
    for i, name in enumerate(EXPECTED):
        buf = io.BytesIO()
        c = canvas.Canvas(buf, pagesize=letter)
        globals()[name](c)
        c.showPage()
        c.save()
        (OUT / f"{name}.pdf").write_bytes(buf.getvalue())
        if name in SCANS:
            (OUT / f"{name}_scan.pdf").write_bytes(_scan(buf.getvalue(), seed=i))
    expected = dict(EXPECTED)
    for name in SCANS:
        expected[f"{name}_scan"] = dict(EXPECTED[name])
    (OUT / "expected.json").write_text(json.dumps(expected, indent=2) + "\n")
    print(f"Wrote {len(expected)} PDFs to {OUT}")


if __name__ == "__main__":
    main()
