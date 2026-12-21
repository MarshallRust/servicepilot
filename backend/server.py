"""
The server. Runs the front end, the API, and the PDF reader from one place.

Start it from the backend folder:
    python3.14 -m uvicorn server:app --reload
Then open http://localhost:8000 and create your organization.

--reload restarts it every time you save a file. Set SP_DEBUG=1 to get the /docs page
for trying the API by hand. It's off normally so the API isn't advertised to anyone.
"""
import logging
import tempfile
import time
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from api import routers
from db import init_db
from parsers import ModelUnavailable, parse_work_order
from security import DEBUG, log, security_middleware, service_desk, uploads_by_user

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

FRONTEND = Path(__file__).parent.parent / "frontend"
MAX_SIZE = 20 * 1024 * 1024     # 20 MB. A one page scan is well under 1 MB
MAX_JSON = 2 * 1024 * 1024      # 2 MB is way more than any work order or invoice. Importing a few thousand fits too

app = FastAPI(title="ServicePilot", docs_url="/docs" if DEBUG else None, redoc_url=None,
              openapi_url="/openapi.json" if DEBUG else None)
init_db()


@app.middleware("http")
async def limit_body(request: Request, call_next):
    """Turns away huge request bodies before they get read into memory."""
    if request.method in ("POST", "PUT", "PATCH") and request.url.path.startswith("/api/"):
        if "chunked" in request.headers.get("transfer-encoding", "").lower():
            return JSONResponse({"detail": "Send a Content-Length"}, status_code=411)
        limit = MAX_SIZE + 64 * 1024 if request.url.path == "/api/parse-work-order" else MAX_JSON
        try:
            size = int(request.headers.get("content-length", "0"))
        except ValueError:
            return JSONResponse({"detail": "Bad Content-Length"}, status_code=400)
        if size > limit:
            return JSONResponse({"detail": "That's too big"}, status_code=413)
    return await call_next(request)


app.middleware("http")(security_middleware)


@app.exception_handler(RequestValidationError)
async def bad_input(request: Request, exc: RequestValidationError):
    """FastAPI's normal answer here repeats back whatever was sent, which could be a password.
    This only says which field was wrong and why."""
    problems = [f"{'.'.join(str(p) for p in e['loc'][1:]) or 'body'}: {e['msg']}" for e in exc.errors()[:5]]
    return JSONResponse({"detail": "; ".join(problems)}, status_code=422)


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=getattr(exc, "headers", None))


@app.exception_handler(Exception)
async def crashed(request: Request, exc: Exception):
    """Anything unexpected gets logged in full on the server, and the browser just gets a
    plain message. Stack traces and file paths never go back to the browser."""
    log.exception("unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse({"detail": "Something went wrong on the server. It's in the server log"}, status_code=500)


for r in routers:
    app.include_router(r)


# This is a plain def, not async def, on purpose. Reading a PDF can take a while (OCR is a
# couple seconds, the model can be a minute), and FastAPI runs plain defs on a separate
# thread so the server doesn't freeze while it's working.
@app.post("/api/parse-work-order")
def parse_upload(file: UploadFile, me=Depends(service_desk)):
    """Takes a work order PDF from any company and gives back a work order to fill in the form with.
    The answer is what parse_work_order gives back: workOrder, warnings, method and source.
    Service desk only, since they're the ones who create work orders."""
    if not uploads_by_user.hit(me.id):
        raise HTTPException(429, "That's a lot of PDFs. Wait a few minutes")
    data = file.file.read(MAX_SIZE + 1)
    if len(data) > MAX_SIZE:
        raise HTTPException(413, "That PDF is too big (20 MB max)")
    if not data.startswith(b"%PDF"):
        raise HTTPException(400, "That file isn't a PDF")

    # The parser wants a file on disk, so save it somewhere temporary and delete it after.
    # Nothing gets kept since these have tenant info in them
    started = time.time()
    with tempfile.NamedTemporaryFile(suffix=".pdf") as tmp:
        tmp.write(data)
        tmp.flush()
        try:
            result = parse_work_order(tmp.name)
        except ModelUnavailable as e:
            log.warning("pdf needed the model but it's unavailable: %s", e)
            raise HTTPException(503, f"{e}. Fill this one in by hand for now")
        except ValueError as e:
            # NotAWorkOrder, or a PDF that's broken
            raise HTTPException(422, str(e))
        except Exception:
            log.exception("pdf reader crashed")
            raise HTTPException(422, "Couldn't read that PDF. Fill this one in by hand")

    # Shows up in journalctl on the Linux box. No tenant info, just how it went
    log.info("parse-work-order: %s (%s) in %.1fs, %d warnings, org=%s",
             result["method"], result["source"], time.time() - started, len(result["warnings"]), me.org_id)
    return result


@app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
def no_such_api(rest: str):
    """Unknown API paths get a JSON 404 instead of falling through to the front end."""
    raise HTTPException(404, "No such API")


# The front end goes last. Anything that isn't /api/... gets a file out of frontend/,
# and / gets index.html
app.mount("/", StaticFiles(directory=FRONTEND, html=True), name="frontend")
