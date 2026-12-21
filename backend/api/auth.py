"""
Signing up, in and out, and accepting invites. Works like Jira:

  - Anyone can create a new organization. Whoever does is its owner and starts out as service desk
  - Nobody can join an existing organization on their own. The service desk adds them (members.py),
    which makes a one-time invite link. The new person opens it and picks their password
  - The same kind of link works as a password reset. The service desk makes a new one for them
"""
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from db import Invite, Organization, User, get_db, now
from security import (check_password, client_ip, current_session, end_all_sessions, end_session,
                      failed_by_email, failed_by_ip, hash_password, invite_checks_by_ip, log,
                      password_problem, signups_by_ip, start_session, token_hash)
from .common import Body, clean, clean_email, me_payload

router = APIRouter(prefix="/api/auth")


class SignupIn(Body):
    orgName: str = Field(min_length=1, max_length=100)
    name: str = Field(min_length=1, max_length=100)
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


class LoginIn(Body):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


class TokenIn(Body):
    token: str = Field(min_length=10, max_length=100)


class AcceptIn(TokenIn):
    password: str = Field(max_length=200)


class PasswordIn(Body):
    current: str = Field(max_length=200)
    new: str = Field(max_length=200)


@router.post("/signup")
def signup(body: SignupIn, request: Request, response: Response, db: Session = Depends(get_db)):
    """Makes a new organization with the person signing up as its owner."""
    ip = client_ip(request)
    if not signups_by_ip.hit(ip):
        raise HTTPException(429, "Too many new accounts from here. Try again in an hour")
    email = clean_email(body.email)
    if not email:
        raise HTTPException(422, "That email doesn't look right")
    problem = password_problem(body.password, email)
    if problem:
        raise HTTPException(422, problem)
    org_name, name = clean(body.orgName), clean(body.name)
    if not org_name or not name:
        raise HTTPException(422, "Fill in your name and your company's name")
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(409, "Couldn't make an account with that email. If you already have one, sign in instead")
    try:
        org = Organization(name=org_name)
        db.add(org)
        db.flush()
        user = User(org_id=org.id, email=email, name=name, role="service_desk",
                    password_hash=hash_password(body.password), is_owner=True)
        db.add(user)
        db.flush()
        sess = start_session(db, user, request, response)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Couldn't make an account with that email. If you already have one, sign in instead")
    log.info("signup org=%s user=%s ip=%s", org.id, user.id, ip)
    return me_payload(sess)


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    ip, email = client_ip(request), clean(body.email).lower()
    if failed_by_email.blocked(email) or failed_by_ip.blocked(ip):
        log.warning("login locked out email=%s ip=%s", email, ip)
        raise HTTPException(429, "Too many wrong passwords. Try again in 15 minutes")
    user = db.scalar(select(User).where(User.email == email))
    # check_password runs even when there's no such user, so both cases take the same time,
    # and the message is the same either way. Nobody can use this to find out who has an account
    if not check_password(user, body.password) or not user.active:
        failed_by_email.hit(email)
        failed_by_ip.hit(ip)
        log.warning("login failed email=%s ip=%s", email, ip)
        raise HTTPException(401, "Wrong email or password")
    failed_by_email.clear(email)
    sess = start_session(db, user, request, response)
    db.commit()
    log.info("login user=%s ip=%s", user.id, ip)
    return me_payload(sess)


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    end_session(db, request, response)
    db.commit()
    return {"ok": True}


@router.get("/me")
def me(sess=Depends(current_session)):
    return me_payload(sess)


def _valid_invite(db, token):
    inv = db.scalar(select(Invite).where(Invite.token_hash == token_hash(token)))
    if not inv or inv.used_at or inv.expires_at < now():
        return None, None
    user = db.get(User, inv.user_id)
    if not user or not user.active:
        return None, None
    return inv, user


@router.post("/invite/check")
def check_invite(body: TokenIn, request: Request, db: Session = Depends(get_db)):
    """Tells the accept page who the invite is for. The token comes in the body, not the URL,
    so it doesn't end up in server logs."""
    if not invite_checks_by_ip.hit(client_ip(request)):
        raise HTTPException(429, "Too many tries. Wait a few minutes")
    inv, user = _valid_invite(db, body.token)
    if not inv:
        raise HTTPException(404, "That link is expired or was already used. Ask your service desk for a new one")
    return {"name": user.name, "email": user.email, "orgName": user.org.name, "reset": user.password_hash is not None}


@router.post("/invite/accept")
def accept_invite(body: AcceptIn, request: Request, response: Response, db: Session = Depends(get_db)):
    if not invite_checks_by_ip.hit(client_ip(request)):
        raise HTTPException(429, "Too many tries. Wait a few minutes")
    inv, user = _valid_invite(db, body.token)
    if not inv:
        raise HTTPException(404, "That link is expired or was already used. Ask your service desk for a new one")
    problem = password_problem(body.password, user.email)
    if problem:
        raise HTTPException(422, problem)
    user.password_hash = hash_password(body.password)
    inv.used_at = now()
    end_all_sessions(db, user.id)        # if it was a reset, sign out wherever the old password was used
    sess = start_session(db, user, request, response)
    db.commit()
    log.info("invite accepted user=%s ip=%s", user.id, client_ip(request))
    return me_payload(sess)


@router.post("/password")
def change_password(body: PasswordIn, request: Request, sess=Depends(current_session), db: Session = Depends(get_db)):
    user = db.get(User, sess.user_id)
    if failed_by_email.blocked(user.email):
        raise HTTPException(429, "Too many wrong passwords. Try again in 15 minutes")
    if not check_password(user, body.current):
        failed_by_email.hit(user.email)
        raise HTTPException(401, "Your current password is wrong")
    problem = password_problem(body.new, user.email)
    if problem:
        raise HTTPException(422, problem)
    user.password_hash = hash_password(body.new)
    end_all_sessions(db, user.id, keep_id=sess.id)      # everywhere else gets signed out
    db.commit()
    log.info("password changed user=%s ip=%s", user.id, client_ip(request))
    return {"ok": True}
