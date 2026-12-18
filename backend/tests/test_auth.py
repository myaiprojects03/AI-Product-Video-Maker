import json
import time

import pytest
from fastapi.testclient import TestClient

from app.api import auth
from app.api.main import create_app
from tests.test_api import BRIEF, Env, env, files, jpeg  # noqa: F401  (env is a fixture)

ME = {"name": "Sam Lee", "email": "sam@example.com", "password": "a-long-enough-password"}


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(projects_dir=tmp_path / "projects")) as c:
        yield c


def signed_up(client, **override):
    return client.post("/api/auth/signup", json={**ME, **override})


# --- signing up ---

def test_sign_up_logs_you_in_and_me_says_who_you_are(client):
    r = signed_up(client)
    assert r.status_code == 201
    assert r.json()["name"] == "Sam Lee" and r.json()["email"] == "sam@example.com"
    assert "password" not in r.text
    assert client.get("/api/auth/me").json()["email"] == "sam@example.com"


def test_the_cookie_cannot_be_read_by_page_scripts(client):
    header = signed_up(client).headers["set-cookie"].lower()
    assert "httponly" in header and "samesite=lax" in header and "path=/" in header


def test_email_is_not_case_sensitive_and_cannot_be_reused(client):
    signed_up(client)
    r = signed_up(client, email="  SAM@Example.com ")
    assert r.status_code == 409 and "already an account" in r.json()["detail"]


@pytest.mark.parametrize("change, message", [
    ({"email": "not-an-email"}, "email"),
    ({"email": "a@b"}, "email"),
    ({"password": "short"}, "password"),
    ({"password": "x" * 129}, "password"),
    ({"name": "   "}, "name"),
    ({"name": "x" * 61}, "name"),
])
def test_bad_sign_ups_get_a_plain_reason(client, change, message):
    r = signed_up(client, **change)
    assert r.status_code == 422 and message in r.json()["detail"].lower()
    assert client.get("/api/auth/me").status_code == 401  # and nobody was logged in


def test_missing_or_wrongly_typed_fields_are_rejected(client):
    assert client.post("/api/auth/signup", json={"email": "a@b.co"}).status_code == 422
    assert client.post("/api/auth/signup", json={**ME, "password": 12345678}).status_code == 422


def test_passwords_and_tokens_are_not_stored_in_the_clear(client, tmp_path):
    signed_up(client)
    token = client.cookies.get(auth.COOKIE)
    on_disk = "".join(p.read_text(encoding="utf-8") for p in (tmp_path / "accounts").glob("*.json"))
    assert ME["password"] not in on_disk and token not in on_disk
    assert json.loads((tmp_path / "accounts" / "users.json").read_text())


def test_two_people_with_the_same_password_get_different_hashes():
    assert auth.hash_password("same-password-1") != auth.hash_password("same-password-1")
    assert auth.check_password("same-password-1", auth.hash_password("same-password-1"))
    assert not auth.check_password("same-password-2", auth.hash_password("same-password-1"))
    assert not auth.check_password("x", "garbage")


# --- logging in and out ---

def test_log_in_and_out(client):
    signed_up(client)
    client.post("/api/auth/logout")
    assert client.get("/api/auth/me").status_code == 401
    r = client.post("/api/auth/login", json={"email": "SAM@example.com", "password": ME["password"]})
    assert r.status_code == 200 and client.get("/api/auth/me").status_code == 200


def test_logging_out_ends_the_session_everywhere(client):
    signed_up(client)
    token = client.cookies.get(auth.COOKIE)
    client.post("/api/auth/logout")
    client.cookies.set(auth.COOKIE, token)  # someone who copied the cookie earlier
    assert client.get("/api/auth/me").status_code == 401


def test_wrong_password_and_unknown_email_look_the_same(client):
    signed_up(client)
    client.post("/api/auth/logout")
    wrong = client.post("/api/auth/login", json={"email": ME["email"], "password": "nope-nope-nope"})
    unknown = client.post("/api/auth/login", json={"email": "who@example.com", "password": "nope-nope-nope"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_too_many_wrong_passwords_pauses_logging_in(client):
    signed_up(client)
    client.post("/api/auth/logout")
    bad = {"email": ME["email"], "password": "wrong-wrong"}
    for _ in range(auth.MAX_FAILURES):
        assert client.post("/api/auth/login", json=bad).status_code == 401
    assert client.post("/api/auth/login", json=bad).status_code == 429
    good = client.post("/api/auth/login", json={**bad, "password": ME["password"]})
    assert good.status_code == 429  # even the right one waits, or the lock would be pointless


def test_a_good_login_clears_earlier_mistakes(client):
    signed_up(client)
    client.post("/api/auth/logout")
    for _ in range(auth.MAX_FAILURES - 1):
        client.post("/api/auth/login", json={"email": ME["email"], "password": "wrong-wrong"})
    assert client.post("/api/auth/login", json={"email": ME["email"], "password": ME["password"]}).status_code == 200
    for _ in range(auth.MAX_FAILURES - 1):
        assert client.post("/api/auth/login", json={"email": ME["email"], "password": "wrong-wrong"}).status_code == 401


def test_sessions_expire(client, monkeypatch):
    signed_up(client)
    real = time.time
    monkeypatch.setattr(auth.time, "time", lambda: real() + (auth.SESSION_DAYS + 1) * 86400)
    assert client.get("/api/auth/me").status_code == 401


def test_accounts_and_sessions_survive_a_restart(tmp_path):
    with TestClient(create_app(projects_dir=tmp_path / "projects")) as first:
        signed_up(first)
        token = first.cookies.get(auth.COOKIE)
    with TestClient(create_app(projects_dir=tmp_path / "projects")) as second:
        second.cookies.set(auth.COOKIE, token)
        assert second.get("/api/auth/me").json()["email"] == ME["email"]


def test_a_made_up_cookie_gets_nowhere(client):
    client.cookies.set(auth.COOKIE, "made-up")
    assert client.get("/api/auth/me").status_code == 401


# --- projects belong to their owner ---

def test_projects_need_a_login(client):
    assert client.get("/api/projects").status_code == 401
    r = client.post("/api/projects", data={"brief": json.dumps(BRIEF)}, files=files(jpeg()))
    assert r.status_code == 401
    assert client.get("/api/projects/" + "0" * 32).status_code == 401


def test_the_public_pages_still_work_without_a_login(client):
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/voices").status_code == 200


def other_person(env: Env) -> TestClient:
    c = TestClient(env.client.app)
    assert c.post("/api/auth/signup", json={**ME}).status_code == 201
    return c


def test_nobody_can_see_or_change_someone_elses_project(env):
    mine = env.ready()
    other = other_person(env)
    pid = mine["id"]
    assert other.get("/api/projects").json() == []
    assert [p["id"] for p in env.client.get("/api/projects").json()] == [pid]
    for method, path, kw in [
        ("get", f"/api/projects/{pid}", {}),
        ("delete", f"/api/projects/{pid}", {}),
        ("post", f"/api/projects/{pid}/script", {}),
        ("post", f"/api/projects/{pid}/cancel", {}),
        ("post", f"/api/projects/{pid}/render", {"json": {"script_revision": 1}}),
        ("get", f"/api/projects/{pid}/photos/1", {}),
        ("get", f"/api/projects/{pid}/video", {}),
        ("put", f"/api/projects/{pid}/script", {"json": {"revision": 1, "scenes": []}}),
    ]:
        r = getattr(other, method)(path, **kw)
        assert r.status_code == 404, (method, path, r.status_code)
    assert env.get(mine)["id"] == pid  # still there for its owner


def test_a_project_without_an_owner_is_hidden_from_everyone(env):
    project = env.create()
    env.runner.store.update(project["id"], lambda p: setattr(p, "owner", None))
    assert env.client.get(f"/api/projects/{project['id']}").status_code == 404
    assert env.client.get("/api/projects").json() == []


def test_a_flood_of_made_up_emails_does_not_grow_memory_forever(client, monkeypatch):
    monkeypatch.setattr(auth, "MAX_TRACKED", 10)
    for n in range(40):
        client.post("/api/auth/login", json={"email": f"nobody{n}@example.com", "password": "wrong-wrong"})
    real = time.monotonic
    monkeypatch.setattr(auth.time, "monotonic", lambda: real() + auth.FAILURE_WINDOW + 1)  # ten minutes later
    client.post("/api/auth/login", json={"email": "last@example.com", "password": "wrong-wrong"})
    assert len(client.app.state.accounts._failures) <= 2
