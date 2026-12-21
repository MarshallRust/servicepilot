"""
Signing in, sessions, and the protections every request goes through.

How sign-in works:
  - Passwords are hashed with Argon2id (what OWASP recommends). The password itself is never stored or logged
  - Signing in makes a random 256-bit token. The browser gets it in a cookie that JavaScript can't
    read (HttpOnly), that only gets sent to this site (SameSite=Strict), and only over HTTPS when the
    site is on HTTPS (Secure). The database only keeps a SHA-256 hash of it, so a copy of the database
    can't be used to sign in as anybody
  - Sessions end after 3 days of not using the app, or 14 days no matter what. Signing out deletes it
  - Too many wrong passwords locks that email (and that IP) out for 15 minutes

How requests that change something are protected (CSRF):
  - The cookie is SameSite=Strict, so another site can't make the browser send it
  - On top of that every POST/PUT/PATCH/DELETE needs an X-CSRF-Token header that matches the session.
    Another site can't read it, so it can't send it
  - And the Origin header, when there is one, has to be this site

Settings (environment variables):
    SP_SECURE_COOKIES   1 to always mark cookies Secure, 0 to never. Default: only when the request came in over HTTPS
    SP_DEBUG            1 turns on /docs. Off by default so the API isn't advertised
"""
import hashlib
import hmac
import logging
import os
import re
import secrets
import threading
import time
from collections import defaultdict, deque
from datetime import timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from db import LoginSession, User, get_db, now

log = logging.getLogger("servicepilot.security")

COOKIE = "sp_session"
IDLE_TIMEOUT = timedelta(days=3)
MAX_SESSION = timedelta(days=14)
INVITE_LIFETIME = timedelta(days=7)
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
DEBUG = os.environ.get("SP_DEBUG") == "1"

# OWASP's minimum Argon2id settings: 19 MiB of memory, 2 passes, 1 thread. Strong enough to make
# guessing slow, light enough that the Linux laptop doesn't choke when a few people sign in at once
hasher = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)
# Checked against when the email doesn't exist, so a wrong email takes as long as a wrong password
# and nobody can tell which emails have accounts by timing it
_DUMMY_HASH = hasher.hash(secrets.token_urlsafe(16))

COMMON_PASSWORDS = {
    "password", "password1", "password123", "123456789012", "qwertyuiop", "iloveyou", "letmein123",
    "welcome123", "admin123456", "passw0rd", "p@ssw0rd", "changeme", "servicepilot", "qwerty123456",
    "111111111111", "abc123456789", "1q2w3e4r5t6y", "trustno1", "football", "baseball", "monkey123",
    "dragon123", "sunshine123", "princess123", "password1234", "123456123456", "000000000000",
}


# ---------- Passwords ----------

def password_problem(password, email=""):
    """Gives back what's wrong with a new password, or None if it's fine. Follows NIST's advice:
    long, not a common one, no silly composition rules."""
    if len(password) < 12:
        return "Password has to be at least 12 characters"
    if len(password) > 128:
        return "Password can't be longer than 128 characters"
    if password.lower() in COMMON_PASSWORDS or len(set(password)) < 4:
        return "That password is too easy to guess"
    local = email.split("@")[0].lower()
    if len(local) >= 4 and local in password.lower():
        return "Password can't have your email in it"
    return None


def hash_password(password):
    return hasher.hash(password)


def check_password(user, password):
    """True if it's right. Also upgrades the hash if the settings above ever get stronger."""
    stored = user.password_hash if user and user.password_hash else _DUMMY_HASH
    try:
        hasher.verify(stored, password)
    except (VerificationError, InvalidHashError):
        return False
    if not (user and user.password_hash):
        return False
    if hasher.check_needs_rehash(user.password_hash):
        user.password_hash = hasher.hash(password)
    return True


# ---------- Tokens ----------

def new_token():
    return secrets.token_urlsafe(32)


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


# ---------- Rate limiting ----------

class RateLimiter:
    """Counts events per key in a sliding window, in memory. Fine for one server process.
    allow() records a hit and says if it's still under the limit."""
    def __init__(self, limit, seconds):
        self.limit, self.seconds = limit, seconds
        self.hits = defaultdict(deque)
        self.lock = threading.Lock()

    def _trim(self, q, t):
        while q and q[0] <= t - self.seconds:
            q.popleft()

    def blocked(self, key):
        with self.lock:
            q = self.hits[key]
            self._trim(q, time.monotonic())
            return len(q) >= self.limit

    def hit(self, key):
        with self.lock:
            t = time.monotonic()
            q = self.hits[key]
            self._trim(q, t)
            q.append(t)
            return len(q) <= self.limit

    def clear(self, key):
        with self.lock:
            self.hits.pop(key, None)


failed_by_email = RateLimiter(5, 15 * 60)      # 5 wrong passwords for one email, then 15 minutes off
failed_by_ip = RateLimiter(20, 15 * 60)        # 20 from one IP across any emails
signups_by_ip = RateLimiter(5, 60 * 60)        # 5 new organizations an hour from one IP
invite_checks_by_ip = RateLimiter(30, 15 * 60) # stops someone guessing invite links
uploads_by_user = RateLimiter(30, 10 * 60)     # PDF reading is the expensive part of the app


def client_ip(request: Request):
    return request.client.host if request.client else "unknown"


# ---------- Sessions ----------

def secure_cookies(request: Request):
    setting = os.environ.get("SP_SECURE_COOKIES", "auto")
    if setting in ("0", "1"):
        return setting == "1"
    return request.url.scheme == "https"


def start_session(db: Session, user: User, request: Request, response: Response):
    """Signs the user in on this browser. Always a brand new token, so a session id
    someone planted before sign-in is worthless after (session fixation)."""
    token = new_token()
    sess = LoginSession(user_id=user.id, token_hash=token_hash(token), csrf_token=new_token(),
                        expires_at=now() + MAX_SESSION)
    db.add(sess)
    user.last_login_at = now()
    # Tidy up this user's old expired sessions while we're here
    db.execute(delete(LoginSession).where(LoginSession.user_id == user.id, LoginSession.expires_at < now()))
    response.set_cookie(COOKIE, token, max_age=int(MAX_SESSION.total_seconds()), httponly=True,
                        samesite="strict", secure=secure_cookies(request), path="/")
    return sess


def end_session(db: Session, request: Request, response: Response):
    token = request.cookies.get(COOKIE)
    if token:
        db.execute(delete(LoginSession).where(LoginSession.token_hash == token_hash(token)))
    response.delete_cookie(COOKIE, path="/", httponly=True, samesite="strict", secure=secure_cookies(request))


def end_all_sessions(db: Session, user_id: int, keep_id: int | None = None):
    """Signs a user out everywhere (password changed, deactivated)."""
    q = delete(LoginSession).where(LoginSession.user_id == user_id)
    if keep_id:
        q = q.where(LoginSession.id != keep_id)
    db.execute(q)


def _load_session(db: Session, request: Request):
    token = request.cookies.get(COOKIE)
    if not token or len(token) > 100:
        return None
    sess = db.scalar(select(LoginSession).where(LoginSession.token_hash == token_hash(token)))
    if not sess:
        return None
    t = now()
    if sess.expires_at < t or sess.last_seen_at + IDLE_TIMEOUT < t or not sess.user.active:
        db.delete(sess)
        db.commit()
        return None
    if (t - sess.last_seen_at).total_seconds() > 60:       # don't write to the database on every request
        sess.last_seen_at = t
        db.commit()
    return sess


def current_session(request: Request, db: Session = Depends(get_db)) -> LoginSession:
    """Dependency for every endpoint that needs someone signed in. Also does the CSRF check
    for anything that changes data."""
    sess = _load_session(db, request)
    if not sess:
        raise HTTPException(401, "Sign in first")
    if request.method not in SAFE_METHODS:
        sent = request.headers.get("x-csrf-token", "")
        if not hmac.compare_digest(sent.encode(), sess.csrf_token.encode()):
            log.warning("csrf token missing or wrong user=%s ip=%s path=%s", sess.user_id, client_ip(request), request.url.path)
            raise HTTPException(403, "Your session token didn't match. Reload the page and try again")
    request.state.user_id = sess.user_id
    return sess


def current_user(sess: LoginSession = Depends(current_session)) -> User:
    return sess.user


def service_desk(user: User = Depends(current_user)) -> User:
    """Dependency for things only the service desk can do."""
    if user.role != "service_desk":
        log.warning("denied: contractor user=%s tried a service desk action", user.id)
        raise HTTPException(403, "Only the service desk can do that")
    return user


# ---------- Checks on every request ----------

CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; "
       "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


def _same_origin(request: Request):
    """The Origin header (browsers send it on anything that changes data) has to be this site.
    Behind tailscale serve the Host can be rewritten, so X-Forwarded-Host counts too."""
    origin = request.headers.get("origin")
    if not origin:
        return True          # not from a browser, or an old one. The CSRF token still has to match
    host = re.sub(r"^https?://", "", origin).rstrip("/").lower()
    allowed = {h.strip().lower() for h in (request.headers.get("host", ""), request.headers.get("x-forwarded-host", "")) if h}
    extra = {o.strip().lower().removeprefix("https://").removeprefix("http://")
             for o in os.environ.get("SP_ALLOWED_ORIGINS", "").split(",") if o.strip()}
    return host in allowed | extra


async def security_middleware(request: Request, call_next):
    """Runs on every request. Blocks cross-site writes and anything that isn't JSON (or a PDF
    upload) on the API, and adds the security headers to every response."""
    from fastapi.responses import JSONResponse
    path = request.url.path
    if path.startswith("/api/") and request.method not in SAFE_METHODS:
        if not _same_origin(request):
            log.warning("blocked cross-site request origin=%s path=%s", request.headers.get("origin"), path)
            return JSONResponse({"detail": "Cross-site request blocked"}, status_code=403)
        ctype = request.headers.get("content-type", "").split(";")[0].strip().lower()
        if ctype not in ("application/json", "multipart/form-data", ""):
            return JSONResponse({"detail": "Send JSON"}, status_code=415)
    response = await call_next(request)
    h = response.headers
    h["Content-Security-Policy"] = CSP
    h["X-Content-Type-Options"] = "nosniff"
    h["X-Frame-Options"] = "DENY"
    h["Referrer-Policy"] = "no-referrer"
    h["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=()"
    h["Cross-Origin-Opener-Policy"] = "same-origin"
    h["Cross-Origin-Resource-Policy"] = "same-origin"
    if request.url.scheme == "https":
        h["Strict-Transport-Security"] = "max-age=31536000"
    if path.startswith("/api/"):
        h["Cache-Control"] = "no-store"      # tenant info shouldn't sit in a browser or proxy cache
    return response
