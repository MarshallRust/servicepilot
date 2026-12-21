"""
The people in an organization. Like Jira's user management:

  - Everyone can see the list (names and roles), so contractors know who else is on a job.
    Only the service desk sees emails
  - Only the service desk can add people, change roles, or deactivate someone
  - People don't get deleted, they get deactivated. Their name stays on the jobs they did,
    they just can't sign in anymore
  - You can't change your own role or deactivate yourself, and the owner always stays an
    active service desk member, so an organization can't lock itself out
"""
from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from db import Invite, User, get_db, now
from security import INVITE_LIFETIME, current_user, end_all_sessions, log, new_token, service_desk, token_hash
from .common import Body, clean, clean_email, member_dict

router = APIRouter(prefix="/api/members")


class MemberIn(Body):
    name: str = Field(min_length=1, max_length=100)
    email: str = Field(max_length=254)
    role: Literal["service_desk", "contractor"] = "contractor"


class MemberPatch(Body):
    name: str | None = Field(None, min_length=1, max_length=100)
    role: Literal["service_desk", "contractor"] | None = None
    active: bool | None = None


def _member(db, member_id, me):
    """A member of MY organization, or 404. Someone from another organization gets the
    same 404 as an id that doesn't exist, so ids can't be probed."""
    u = db.get(User, member_id)
    if not u or u.org_id != me.org_id:
        raise HTTPException(404, "No one like that in your organization")
    return u


def _make_invite(db, user, me):
    db.execute(delete(Invite).where(Invite.user_id == user.id, Invite.used_at.is_(None)))   # old links stop working
    token = new_token()
    db.add(Invite(user_id=user.id, token_hash=token_hash(token), expires_at=now() + INVITE_LIFETIME, created_by=me.id))
    return token


@router.get("")
def list_members(me: User = Depends(current_user), db: Session = Depends(get_db)):
    people = db.scalars(select(User).where(User.org_id == me.org_id).order_by(User.name)).all()
    return [member_dict(u, me) for u in people]


@router.post("")
def add_member(body: MemberIn, me: User = Depends(service_desk), db: Session = Depends(get_db)):
    """Adds someone and gives back their invite link token. The front end shows the link
    to copy and send them (there's no email sending yet)."""
    email, name = clean_email(body.email), clean(body.name)
    if not email or not name:
        raise HTTPException(422, "Fill in a name and a real email")
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(409, "That email already has a ServicePilot account")
    user = User(org_id=me.org_id, email=email, name=name, role=body.role)
    db.add(user)
    db.flush()
    token = _make_invite(db, user, me)
    db.commit()
    log.info("member added org=%s user=%s role=%s by=%s", me.org_id, user.id, user.role, me.id)
    return {"member": member_dict(user, me), "inviteToken": token,
            "expiresDays": INVITE_LIFETIME // timedelta(days=1)}


@router.post("/{member_id}/invite")
def new_invite(member_id: int, me: User = Depends(service_desk), db: Session = Depends(get_db)):
    """A new invite link, or a password reset link for someone who's already set up."""
    user = _member(db, member_id, me)
    if not user.active:
        raise HTTPException(400, "Reactivate them first")
    token = _make_invite(db, user, me)
    db.commit()
    log.info("invite link made org=%s user=%s by=%s", me.org_id, user.id, me.id)
    return {"inviteToken": token, "expiresDays": INVITE_LIFETIME // timedelta(days=1)}


@router.patch("/{member_id}")
def update_member(member_id: int, body: MemberPatch, me: User = Depends(service_desk), db: Session = Depends(get_db)):
    user = _member(db, member_id, me)
    changing_access = (body.role is not None and body.role != user.role) or (body.active is not None and body.active != user.active)
    if changing_access and user.id == me.id:
        raise HTTPException(400, "You can't change your own role or deactivate yourself")
    if changing_access and user.is_owner:
        raise HTTPException(400, "The organization's owner always stays an active service desk member")
    if body.name is not None:
        name = clean(body.name)
        if not name:
            raise HTTPException(422, "Name can't be blank")
        user.name = name
    if body.role is not None:
        user.role = body.role
    if body.active is not None:
        user.active = body.active
        if not body.active:
            end_all_sessions(db, user.id)        # signed out everywhere right away
    db.commit()
    log.info("member changed org=%s user=%s role=%s active=%s by=%s", me.org_id, user.id, user.role, user.active, me.id)
    return member_dict(user, me)
