"""
The local server. Runs the front end and the PDF reader from one place.

Start it from the backend folder:
    python3.14 -m uvicorn server:app --reload
Then open http://localhost:8000

--reload restarts it every time you save a file. /docs has a page where you can
try the API without the front end.
"""
import tempfile
from pathlib import Path

from fastapi import FastAPI, HTTPException, UploadFile
from fastapi.staticfiles import StaticFiles

from parsers import parse_work_order
from parsers.catalyst.mapper import to_work_order

FRONTEND = Path(__file__).parent.parent / "frontend"
MAX_SIZE = 20 * 1024 * 1024     # 20 MB. A one page scan is well under 1 MB

app = FastAPI(title="ServicePilot")


# This is a plain def, not async def, on purpose. Reading a PDF (especially OCR) takes a
# second or two, and FastAPI runs plain defs on a separate thread so the server
# doesn't freeze while it's working.
@app.post("/api/parse-work-order")
def parse_upload(file: UploadFile):
    """Takes a work order PDF and gives back a work order to fill in the form with."""
    data = file.file.read()
    if not data.startswith(b"%PDF"):
        raise HTTPException(400, "That file isn't a PDF")
    if len(data) > MAX_SIZE:
        raise HTTPException(400, "That PDF is too big (20 MB max)")

    # The parser wants a file on disk, so save it somewhere temporary and delete it after.
    # Nothing gets kept since these have tenant info in them
    with tempfile.NamedTemporaryFile(suffix=".pdf") as tmp:
        tmp.write(data)
        tmp.flush()
        try:
            result = parse_work_order(tmp.name)
        except ValueError as e:
            # The parser raises this when it can't find Catalyst's form on the page
            raise HTTPException(422, str(e))

    work_order, warnings = to_work_order(result)
    return {
        "workOrder": work_order,
        "warnings": warnings,
        "ambiguous": result["ambiguous"],
        "source": result["source"],      # "text" or "ocr"
    }


# The front end goes last. Anything that isn't /api/... gets a file out of frontend/,
# and / gets index.html
app.mount("/", StaticFiles(directory=FRONTEND, html=True), name="frontend")
