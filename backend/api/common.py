"""Things every API file uses: the base for request bodies, text cleanup, and turning
database rows into what the front end gets."""
import re

from pydantic import BaseModel, ConfigDict

EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class Body(BaseModel):
    """Base for every request body. extra="forbid" means a field the endpoint doesn't expect
    gets the whole request rejected, so nobody can sneak in "role": "service_desk" or
    "org_id": 2 and have it stick."""
    model_config = ConfigDict(extra="forbid")


def clean(s):
    """Strips control characters (except newlines and tabs) and the spaces at the ends.
    HTML isn't touched here. It's stored as plain text and the front end always shows it
    as text, never as markup."""
    return _CONTROL.sub("", s or "").strip()


def clean_email(s):
    email = clean(s).lower()
    return email if len(email) <= 254 and EMAIL.match(email) else None


def ms(dt):
    """datetime to the JavaScript timestamp the front end already uses for work orders."""
    from datetime import timezone
    return int(dt.replace(tzinfo=timezone.utc).timestamp() * 1000) if dt else None


def me_payload(sess):
    u = sess.user
    return {"user": {"id": u.id, "name": u.name, "email": u.email, "role": u.role, "isOwner": u.is_owner},
            "org": {"id": u.org.id, "name": u.org.name},
            "csrfToken": sess.csrf_token}


def member_dict(u, viewer):
    d = {"id": u.id, "name": u.name, "role": u.role, "active": u.active,
         "pending": u.password_hash is None, "isOwner": u.is_owner}
    if viewer.role == "service_desk":      # contractors see names, not everybody's email
        d["email"] = u.email
    return d
