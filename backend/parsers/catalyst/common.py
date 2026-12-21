"""Stuff both text.py and scan.py use. Keeping it in one place means the two of them
always give back the same names and split things the same way."""
import re

GREY = (0.8, 0.8, 0.8)    # label cells
WHITE = (1.0, 1.0, 1.0)   # value cells
DATE = re.compile(r"\d{1,2}/\d{1,2}/\d{2,4}")    # 9/23/2026 or 9/23/26

# The columns in the "Contacts Named On Lease" table, spelled how Catalyst prints them
CONTACT_COLUMNS = ["Role", "Name", "Home Phone", "Work Phone", "Mobile", "Email"]


def color(rect):
    """The fill color of a box from pdfplumber. Rounded so 0.8000001 still counts as grey."""
    c = rect.get("non_stroking_color")
    return tuple(round(v, 2) for v in c) if isinstance(c, (tuple, list)) and len(c) == 3 else None


def split_shared_cell(lines, labels):
    """For the one cell that has two labels, "Scheduled End Date" and "Key Code".
    Both values are in one box and you can't tell which is which by where they sit,
    so anything that's a date goes to the Date label and everything else goes to the other one.
    Gives back {label: value}."""
    date_label = next((lab for lab in labels if "Date" in lab), None)
    others = [lab for lab in labels if lab != date_label]
    out = {lab: [] for lab in labels}
    for ln in lines:
        is_date = DATE.fullmatch(ln.strip())
        target = date_label if (is_date and date_label) else (others[0] if others else labels[0])
        out[target].append(ln)
    return {lab: "\n".join(v) for lab, v in out.items()}
