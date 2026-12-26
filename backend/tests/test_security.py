"""Seed credentials, account constraints, request size limits and rate limits."""
import asyncio
import uuid

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

from app import seed
from app.auth.supabase_client import supabase_auth
from app.config import settings
from app.db.session import get_db
from app.main import app
from app.models.user import User
from app.utils import body_limit
from app.utils.rate_limit import SlidingWindowLimiter
from conftest import make_user, mock_auth


@pytest.fixture
def client():
    app.dependency_overrides[get_db] = lambda: None
    yield TestClient(app, raise_server_exceptions=False)
    app.dependency_overrides.clear()


# ── Seed password ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("value", [None, "", "short", "Password123!", "password123!"])
def test_seeder_refuses_missing_weak_or_published_password(monkeypatch, value):
    monkeypatch.setattr(settings, "SEED_PASSWORD", value)
    with pytest.raises(RuntimeError, match="SEED_PASSWORD"):
        seed.resolve_seed_password()


def test_seeder_uses_configured_password(monkeypatch):
    monkeypatch.setattr(settings, "SEED_PASSWORD", "a-private-passphrase")
    assert seed.resolve_seed_password() == "a-private-passphrase"


@pytest.mark.parametrize("reset", [False, True])
def test_existing_accounts_change_password_only_on_request(monkeypatch, reset):
    user_id = "00000000-0000-0000-0000-000000000001"
    changed = []

    async def existing(email):
        return {"id": user_id}

    async def set_password(uid, password):
        changed.append((uid, password))

    class FakeDb:
        def query(self, _model):
            return self

        def filter(self, *_):
            return self

        def first(self):
            return User(id=user_id, email="a@x.io", role="admin", name="A")

    monkeypatch.setattr(supabase_auth, "_admin_get_user_by_email", existing)
    monkeypatch.setattr(supabase_auth, "admin_set_password", set_password)
    asyncio.run(seed.provision_user(FakeDb(), "a@x.io", "A", "admin", "new-password", reset_password=reset))
    assert changed == ([(user_id, "new-password")] if reset else [])


# ── Body size ─────────────────────────────────────────────────────────────────

def test_declared_oversize_body_is_rejected_with_envelope_and_cors(client):
    res = client.post(
        "/api/auth/login",
        content=b"x" * (body_limit.DEFAULT_LIMIT + 1),
        headers={"Content-Type": "application/json", "Origin": "http://localhost:5173"},
    )
    assert res.status_code == 413
    error = res.json()["error"]
    assert error["request_id"] == res.headers["X-Request-ID"]
    assert res.headers["access-control-allow-origin"] == "http://localhost:5173"


@pytest.mark.parametrize("path,content_type", [
    ("/api/auth/login", "application/json"),
    ("/api/materials", "multipart/form-data; boundary=b"),
])
def test_chunked_oversize_body_is_cut_off(client, monkeypatch, path, content_type):
    monkeypatch.setattr(body_limit, "UPLOAD_LIMIT", 200_000)
    monkeypatch.setattr(body_limit, "DEFAULT_LIMIT", 200_000)
    sent = []

    def chunks():
        yield b'--b\r\nContent-Disposition: form-data; name="file"; filename="a.pdf"\r\n\r\n'
        for _ in range(100):
            sent.append(1)
            yield b"x" * 10_000

    res = client.post(path, content=chunks(), headers={"Content-Type": content_type})
    assert res.status_code == 413


def test_uploads_may_exceed_the_default_limit(client):
    # Gets past the size check and fails on authentication instead.
    res = client.post("/api/materials", files={"file": ("a.pdf", b"x" * (2 * 1024 * 1024))},
                      data={"subject_id": "00000000-0000-0000-0000-000000000001"})
    assert res.status_code in (401, 403)


# ── Rate limits ───────────────────────────────────────────────────────────────

def test_limiter_blocks_then_recovers_and_keeps_keys_apart():
    now = [0.0]
    limiter = SlidingWindowLimiter(60, clock=lambda: now[0])
    limiter.hit("a", 2)
    now[0] = 10
    limiter.hit("a", 2)
    with pytest.raises(HTTPException) as excinfo:
        limiter.hit("a", 2)
    assert excinfo.value.status_code == 429
    assert excinfo.value.headers["Retry-After"] == "50"
    limiter.hit("b", 2)
    now[0] = 60
    limiter.hit("a", 2)  # the first call has left the window
    with pytest.raises(HTTPException):
        limiter.hit("a", 2)


def test_chat_is_limited_per_student(client, monkeypatch):
    monkeypatch.setattr(settings, "RATE_LIMIT_CHAT_PER_MINUTE", 2)
    body = {"subject_id": "bad"}  # limits apply before the body is judged
    first, second = (User(id=i, email=f"{i}", role="student", name="S") for i in ("s1", "s2"))
    mock_auth(first)
    assert [client.post("/api/chat", json=body).status_code for _ in range(3)] == [422, 422, 429]
    mock_auth(second)
    assert client.post("/api/chat", json=body).status_code == 422


@pytest.mark.parametrize("path,role", [("/api/flashcard-decks", "student"), ("/api/quiz/generate", "teacher")])
def test_generation_is_limited(client, monkeypatch, path, role):
    monkeypatch.setattr(settings, "RATE_LIMIT_GENERATION_PER_HOUR", 1)
    mock_auth(User(id="u", email="u", role=role, name="U"))
    assert [client.post(path, json={}).status_code for _ in range(2)] == [422, 429]


def test_repeated_failed_logins_lock_that_address_only(client, monkeypatch):
    monkeypatch.setattr(settings, "RATE_LIMIT_LOGIN_FAILURES", 2)

    async def reject(email, password):
        raise ValueError("Invalid login credentials")

    monkeypatch.setattr(supabase_auth, "login", reject)

    def attempt(email):
        return client.post("/api/auth/login", json={"email": email, "password": "guess"})

    assert [attempt(e).status_code for e in ("a@x.io", "A@x.io", "a@x.io")] == [401, 401, 429]
    assert "Retry-After" in attempt("a@x.io").headers
    assert attempt("b@x.io").status_code == 401

    # A stranger's guesses do not lock out the owner, up to a higher ceiling.
    def attempt_from(ip):
        elsewhere = TestClient(app, raise_server_exceptions=False, client=(ip, 1))
        return elsewhere.post("/api/auth/login", json={"email": "a@x.io", "password": "guess"}).status_code

    limit = settings.RATE_LIMIT_LOGIN_FAILURES * 10
    assert [attempt_from(f"10.0.0.{i}") for i in range(limit - 1)] == [401] * (limit - 2) + [429]


# ── Account constraints ───────────────────────────────────────────────────────

@pytest.mark.parametrize("values", [{"email": "Mixed@examai.com"}, {"role": "superuser"}])
def test_database_refuses_mixed_case_emails_and_unknown_roles(ctx, values):
    _, db = ctx
    db.add(User(**{"id": uuid.uuid4(), "email": "a@examai.com", "role": "student", "name": "A", **values}))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_losing_the_race_for_an_email_is_a_409_and_removes_the_auth_account(ctx, monkeypatch):
    client, db = ctx
    mock_auth(make_user(db, "admin", "admin@examai.com"))
    new_id, removed = str(uuid.uuid4()), []

    async def create(email, password):
        make_user(db, "student", email)  # someone else gets there first
        return {"id": new_id}

    async def delete(user_id):
        removed.append(user_id)

    monkeypatch.setattr(supabase_auth, "admin_create_user", create)
    monkeypatch.setattr(supabase_auth, "admin_delete_user", delete)
    res = client.post("/api/admin/users", json={
        "email": "New@examai.com", "password": "long-enough-1", "name": "New", "role": "student"})
    assert res.status_code == 409, res.text
    assert removed == [new_id]
