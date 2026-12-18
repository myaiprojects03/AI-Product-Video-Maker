"""Accounts for people using this app on this computer.

Accounts are kept in two small files next to the projects (outputs/accounts/). Passwords are
never stored, only a salted scrypt hash of them. A log-in gives the browser a random token in
an HttpOnly cookie; only a hash of that token is kept, so the files can't be used to sign in.
There is no email sending, so there is no "forgot password": this is a local app.
"""

import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
import uuid
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, field_validator

COOKIE = "session"
SESSION_DAYS = 30
MIN_PASSWORD, MAX_PASSWORD = 8, 128
MAX_FAILURES, FAILURE_WINDOW = 5, 600  # five wrong passwords in ten minutes pauses log-ins
MAX_TRACKED = 1000  # emails remembered at once, so a flood of made-up ones can't grow memory forever
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# A real hash to compare against when the email is unknown, so "no such account" and
# "wrong password" take the same time and can't be told apart.
_DECOY = "scrypt$00000000000000000000000000000000$" + "00" * 32


class AuthError(Exception):
    """Something the person can fix: a taken email, a wrong password. Safe to show them."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class User:
    id: str
    name: str
    email: str


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or os.urandom(16)
    key = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${key.hex()}"


def check_password(password: str, stored: str) -> bool:
    try:
        _, salt, key = stored.split("$")
        expected = bytes.fromhex(key)
        actual = hashlib.scrypt(password.encode("utf-8"), salt=bytes.fromhex(salt), n=2**14, r=8, p=1, dklen=32)
    except ValueError:
        return False
    return hmac.compare_digest(actual, expected)


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class AccountStore:
    def __init__(self, root: Path):
        self.root = root
        self._lock = threading.RLock()
        self._failures: dict[str, deque[float]] = defaultdict(deque)

    # --- files ---

    def _load(self, name: str) -> dict:
        try:
            return json.loads((self.root / name).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except ValueError:  # damaged file: better to start empty than refuse every log-in
            return {}

    def _save(self, name: str, data: dict) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        path = self.root / name
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(temp, path)

    # --- accounts ---

    @staticmethod
    def clean_email(email: str) -> str:
        email = email.strip().lower()
        if len(email) > 254 or not _EMAIL.match(email):
            raise AuthError("That doesn't look like an email address.", 422)
        return email

    def sign_up(self, name: str, email: str, password: str) -> User:
        email = self.clean_email(email)
        name = " ".join(name.split())
        if not 1 <= len(name) <= 60:
            raise AuthError("Please enter your name (up to 60 characters).", 422)
        if not MIN_PASSWORD <= len(password) <= MAX_PASSWORD:
            raise AuthError(f"Use a password between {MIN_PASSWORD} and {MAX_PASSWORD} characters.", 422)
        record = {"name": name, "email": email, "password": hash_password(password),
                  "created_at": datetime.now(timezone.utc).isoformat()}
        with self._lock:
            users = self._load("users.json")
            if any(u["email"] == email for u in users.values()):
                raise AuthError("There's already an account with that email. Try logging in instead.", 409)
            user_id = uuid.uuid4().hex
            users[user_id] = record
            self._save("users.json", users)
        return User(user_id, name, email)

    def log_in(self, email: str, password: str) -> User:
        email = email.strip().lower()
        self._check_not_locked(email)
        with self._lock:
            users = self._load("users.json")
        found = next(((i, u) for i, u in users.items() if u["email"] == email), None)
        ok = check_password(password, found[1]["password"] if found else _DECOY)
        if not (found and ok):
            self._failures[email].append(time.monotonic())
            raise AuthError("That email and password don't match.", 401)
        self._failures.pop(email, None)
        return User(found[0], found[1]["name"], email)

    def _check_not_locked(self, email: str) -> None:
        if len(self._failures) > MAX_TRACKED:
            now = time.monotonic()
            for key in [k for k, v in self._failures.items() if not v or now - v[-1] > FAILURE_WINDOW]:
                del self._failures[key]
        recent = self._failures[email]
        while recent and time.monotonic() - recent[0] > FAILURE_WINDOW:
            recent.popleft()
        if len(recent) >= MAX_FAILURES:
            raise AuthError("Too many wrong attempts. Please wait a few minutes and try again.", 429)

    def get_user(self, user_id: str) -> User | None:
        with self._lock:
            u = self._load("users.json").get(user_id)
        return User(user_id, u["name"], u["email"]) if u else None

    # --- sessions ---

    def start_session(self, user: User) -> str:
        token = secrets.token_urlsafe(32)
        now = time.time()
        with self._lock:
            sessions = {k: v for k, v in self._load("sessions.json").items() if v["expires"] > now}
            sessions[_digest(token)] = {"user": user.id, "expires": now + SESSION_DAYS * 86400}
            self._save("sessions.json", sessions)
        return token

    def user_for(self, token: str | None) -> User | None:
        if not token:
            return None
        with self._lock:
            entry = self._load("sessions.json").get(_digest(token))
        if not entry or entry["expires"] <= time.time():
            return None
        return self.get_user(entry["user"])

    def end_session(self, token: str | None) -> None:
        if not token:
            return
        with self._lock:
            sessions = self._load("sessions.json")
            if sessions.pop(_digest(token), None) is not None:
                self._save("sessions.json", sessions)


# --- the web side ---

router = APIRouter(prefix="/api/auth")


def _accounts(request: Request) -> AccountStore:
    return request.app.state.accounts


def current_user(request: Request) -> User:
    user = _accounts(request).user_for(request.cookies.get(COOKIE))
    if not user:
        raise HTTPException(401, "Please log in to continue.")
    return user


class UserOut(BaseModel):
    id: str
    name: str
    email: str


class SignUp(BaseModel):
    name: str
    email: str
    password: str

    @field_validator("name", "email", "password")
    @classmethod
    def _text(cls, v: str) -> str:
        if not isinstance(v, str):
            raise ValueError("must be text")
        return v


class LogIn(BaseModel):
    email: str
    password: str


def _start(request: Request, response: Response, user: User) -> UserOut:
    token = _accounts(request).start_session(user)
    response.set_cookie(
        COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True, samesite="lax", path="/",
    )  # not "secure": the app runs on http://localhost
    return UserOut(id=user.id, name=user.name, email=user.email)


def _fail(e: AuthError) -> HTTPException:
    return HTTPException(e.status, str(e))


@router.post("/signup", response_model=UserOut, status_code=201)
def sign_up(request: Request, response: Response, body: SignUp) -> UserOut:
    try:
        user = _accounts(request).sign_up(body.name, body.email, body.password)
    except AuthError as e:
        raise _fail(e) from None
    return _start(request, response, user)


@router.post("/login", response_model=UserOut)
def log_in(request: Request, response: Response, body: LogIn) -> UserOut:
    try:
        user = _accounts(request).log_in(body.email, body.password)
    except AuthError as e:
        raise _fail(e) from None
    return _start(request, response, user)


@router.post("/logout", status_code=204)
def log_out(request: Request) -> Response:
    _accounts(request).end_session(request.cookies.get(COOKIE))
    response = Response(status_code=204)
    response.delete_cookie(COOKIE, path="/")
    return response


@router.get("/me", response_model=UserOut)
def me(request: Request) -> UserOut:
    user = current_user(request)
    return UserOut(id=user.id, name=user.name, email=user.email)
