"""Regression tests for the December 2026 audit fixes."""
import asyncio
import json
import uuid
from io import BytesIO

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError
from qdrant_client import QdrantClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth.dependencies import get_current_user
from app.auth.supabase_client import (
    SupabaseAuthClient,
    SupabaseRateLimitError,
    SupabaseUpstreamError,
    supabase_auth,
)
from app.config import Settings, settings
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models.flashcard import Flashcard, FlashcardDeck
from app.models.material import Material
from app.models.quiz import Quiz
from app.models.subject import StudentSubject, Subject, SubjectTeacher
from app.models.user import User
from app.routes import admin as admin_routes
from app.services import material_ingestion_service as ingestion
from app.services.ingestion import embedder as embedder_module
from app.services.ingestion.chunker import chunk_documents
from app.services.ingestion.parsers import PARSERS
from app.services.ingestion.pipeline import IngestionPipeline
from app.utils.qdrant_client import PAYLOAD_INDEXES, QdrantStore, point_id
from app.utils.storage import StorageClient, safe_storage_path
from conftest import (
    make_attempt,
    make_material,
    make_quiz,
    make_subject,
    make_user,
    mock_auth,
    question_payload,
    quiz_payload,
)


@pytest.fixture
def ctx():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False)

    def override_get_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    db = factory()
    yield TestClient(app, raise_server_exceptions=False), db
    db.close()
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_current_user, None)


def seed_class(db):
    teacher = make_user(db, "teacher", "t@examai.com")
    student = make_user(db, "student", "s@examai.com")
    subject = make_subject(db)
    db.add_all([
        SubjectTeacher(subject_id=subject.id, teacher_id=teacher.id),
        StudentSubject(subject_id=subject.id, student_id=student.id),
    ])
    db.commit()
    return teacher, student, subject


class FakeStorage:
    def __init__(self, *, fail_upload=False, fail_delete=False):
        self.objects = {}
        self.fail_upload = fail_upload
        self.fail_delete = fail_delete

    async def upload(self, path, data, content_type):
        if self.fail_upload:
            raise httpx.ConnectError("secret-internal-host refused")
        self.objects[path] = data

    async def download(self, path):
        if path not in self.objects:
            request = httpx.Request("GET", "http://storage")
            raise httpx.HTTPStatusError(
                "missing", request=request,
                response=httpx.Response(400, text='{"error":"not_found"}', request=request),
            )
        return self.objects[path]

    async def delete(self, path):
        if self.fail_delete:
            raise httpx.ConnectError("down")
        self.objects.pop(path, None)


class FakeStore:
    """Qdrant double whose upsert can be made to fail."""

    def __init__(self, fail=False):
        self.fail = fail
        self.points = {}
        self.deleted = []

    def ensure_collection(self, dimension):
        pass

    def delete_material_tail(self, material_id, chunk_count):
        pass

    def delete_material(self, material_id):
        self.deleted.append(material_id)

    def upsert(self, vectors, payloads, ids):
        if self.fail:
            raise ConnectionError("qdrant secret-internal-host down")
        self.points.update(zip(ids, payloads))


class FakeEmbedder:
    def embed(self, texts):
        return [[1.0] for _ in texts]


def docx_bytes(*paragraphs, table=None):
    from docx import Document

    document = Document()
    for paragraph in paragraphs:
        document.add_paragraph(paragraph)
    if table:
        grid = document.add_table(rows=len(table), cols=len(table[0]))
        for r, row in enumerate(table):
            for c, value in enumerate(row):
                grid.cell(r, c).text = value
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


# ── Admin ─────────────────────────────────────────────────────────────────────

def test_deleting_subject_with_content_cascades_and_cleans_assets(ctx, monkeypatch):
    client, db = ctx
    teacher, student, subject = seed_class(db)
    material = make_material(db, subject, teacher)
    make_quiz(db, subject, teacher)
    db.add(FlashcardDeck(student_id=student.id, subject_id=subject.id, title="Deck", source_material_ids=[]))
    db.commit()
    expected = [(material.id, material.storage_path)]
    cleaned = []

    async def record(assets):
        cleaned.extend(assets)

    monkeypatch.setattr(admin_routes, "cleanup_material_assets", record)
    mock_auth(make_user(db, "admin", "admin@examai.com"))
    res = client.delete(f"/api/admin/subjects/{subject.id}")

    assert res.status_code == 200, res.text
    assert cleaned == expected
    db.expire_all()
    for model in (Subject, Material, Quiz, FlashcardDeck, SubjectTeacher, StudentSubject):
        assert db.query(model).count() == 0


def test_deleting_teacher_cleans_their_material_assets(ctx, monkeypatch):
    client, db = ctx
    teacher, _, subject = seed_class(db)
    material = make_material(db, subject, teacher)
    expected = [(material.id, material.storage_path)]
    cleaned = []

    async def record(assets):
        cleaned.extend(assets)

    async def fake_delete(user_id):
        return None

    monkeypatch.setattr(admin_routes, "cleanup_material_assets", record)
    monkeypatch.setattr(supabase_auth, "admin_delete_user", fake_delete)
    mock_auth(make_user(db, "admin", "admin@examai.com"))
    assert client.delete(f"/api/admin/users/{teacher.id}").status_code == 200
    assert cleaned == expected


def test_asset_cleanup_continues_after_a_failure():
    first, second = uuid.uuid4(), uuid.uuid4()
    store = FakeStore()
    asyncio.run(ingestion.cleanup_material_assets(
        [(first, "a"), (second, "b")], storage=FakeStorage(fail_delete=True), qdrant=store
    ))
    assert store.deleted == [first, second]


def test_whitespace_only_names_are_rejected(ctx):
    client, db = ctx
    mock_auth(make_user(db, "admin", "admin@examai.com"))
    subject = make_subject(db)
    student = make_user(db, "student", "s@examai.com")
    assert client.post("/api/admin/subjects", json={"name": "   "}).status_code == 422
    assert client.patch(f"/api/admin/subjects/{subject.id}", json={"name": " "}).status_code == 422
    assert client.patch(f"/api/admin/users/{student.id}", json={"name": " "}).status_code == 422
    assert client.post("/api/admin/subjects", json={"name": "  Biology "}).json()["data"]["name"] == "Biology"


def test_search_treats_like_wildcards_literally(ctx):
    client, db = ctx
    mock_auth(make_user(db, "admin", "admin@examai.com"))
    make_user(db, "student", "a_b@examai.com")
    make_user(db, "student", "axb@examai.com")
    totals = {
        term: client.get("/api/admin/users", params={"search": term}).json()["data"]["total"]
        for term in ("a_b", "%", "A_B")
    }
    assert totals == {"a_b": 1, "%": 0, "A_B": 1}


@pytest.fixture
def orphan_auth_account(monkeypatch):
    """Supabase already has an account for the email the admin is adding."""
    calls = {"password": [], "deleted": []}
    account_id = uuid.uuid4()

    async def fake_create(email, password):
        return {"id": str(account_id), "email": email, "already_existed": True}

    async def fake_set_password(user_id, password):
        calls["password"].append((user_id, password))

    async def fake_delete(user_id):
        calls["deleted"].append(user_id)

    monkeypatch.setattr(supabase_auth, "admin_create_user", fake_create)
    monkeypatch.setattr(supabase_auth, "admin_set_password", fake_set_password)
    monkeypatch.setattr(supabase_auth, "admin_delete_user", fake_delete)
    return account_id, calls


def test_creating_user_adopts_orphan_auth_account_with_new_password(ctx, orphan_auth_account):
    client, db = ctx
    account_id, calls = orphan_auth_account
    mock_auth(make_user(db, "admin", "admin@examai.com"))
    res = client.post("/api/admin/users", json={
        "email": "back@examai.com", "name": "Back", "role": "student", "password": "Password123!"})
    assert res.status_code == 201, res.text
    assert calls == {"password": [(str(account_id), "Password123!")], "deleted": []}


def test_creating_user_never_deletes_or_hijacks_a_claimed_auth_account(ctx, orphan_auth_account):
    client, db = ctx
    account_id, calls = orphan_auth_account
    db.add(User(id=account_id, email="old@examai.com", role="teacher", name="Owner"))
    db.commit()
    mock_auth(make_user(db, "admin", "admin@examai.com"))
    res = client.post("/api/admin/users", json={
        "email": "new@examai.com", "name": "New", "role": "student", "password": "Password123!"})
    assert res.status_code == 409
    assert calls == {"password": [], "deleted": []}


# ── Auth ──────────────────────────────────────────────────────────────────────

def supabase_with(handler) -> SupabaseAuthClient:
    client = SupabaseAuthClient()
    client.client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return client


@pytest.mark.parametrize("status,error", [
    (401, ValueError), (403, ValueError), (429, SupabaseRateLimitError), (503, SupabaseUpstreamError),
])
def test_verify_token_separates_bad_tokens_from_outages(status, error):
    with pytest.raises(error):
        asyncio.run(supabase_with(lambda request: httpx.Response(status)).verify_token("t"))


def test_provider_outage_is_503_not_401(ctx, monkeypatch):
    client, _ = ctx

    async def down(token):
        raise SupabaseUpstreamError("HTTP 503")

    monkeypatch.setattr(supabase_auth, "verify_token", down)
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer t"}).status_code == 503


@pytest.mark.parametrize("body", [
    {"error_code": "email_exists", "msg": "A user with this email address has already been registered"},
    {"msg": "User already registered"},
])
def test_duplicate_email_resolves_to_the_existing_account(body):
    def handler(request):
        if request.method == "POST":
            return httpx.Response(422, json=body)
        return httpx.Response(200, json={"users": [{"id": "abc", "email": "x@examai.com"}]})

    user = asyncio.run(supabase_with(handler).admin_create_user("x@examai.com", "Password123!"))
    assert user["id"] == "abc" and user["already_existed"] is True


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer expired"}])
def test_logout_always_clears_the_refresh_cookie(ctx, monkeypatch, headers):
    client, _ = ctx

    async def fail(token):
        raise SupabaseUpstreamError("down")

    monkeypatch.setattr(supabase_auth, "logout", fail)
    res = client.post("/api/auth/logout", headers=headers)
    assert res.status_code == 200
    cookie = res.headers["set-cookie"]
    assert cookie.startswith('examai_refresh=""') and "Max-Age=0" in cookie and "Path=/api/auth" in cookie


def make_settings(**overrides) -> Settings:
    base = {
        "SUPABASE_URL": "https://x.supabase.co", "SUPABASE_ANON_KEY": "k", "SUPABASE_SERVICE_ROLE_KEY": "k",
        "DATABASE_URL": "postgresql://localhost/x", "SUPABASE_STORAGE_BUCKET": "b",
        "QDRANT_URL": "https://q", "QDRANT_API_KEY": "k", "GEMINI_API_KEY": "k",
    }
    return Settings(_env_file=None, **{**base, **overrides})


@pytest.mark.parametrize("env,configured,samesite,secure", [
    ("local", None, "lax", False),
    ("production", None, "none", True),
    ("production", "lax", "lax", True),
    ("local", "none", "none", True),
    ("production", "", "none", True),
])
def test_refresh_cookie_policy(monkeypatch, env, configured, samesite, secure):
    monkeypatch.delenv("REFRESH_COOKIE_SAMESITE", raising=False)
    config = make_settings(APP_ENV=env, REFRESH_COOKIE_SAMESITE=configured)
    assert (config.refresh_cookie_samesite, config.refresh_cookie_secure) == (samesite, secure)


def test_invalid_log_level_is_rejected():
    assert make_settings(LOG_LEVEL="debug").LOG_LEVEL == "DEBUG"
    with pytest.raises(ValidationError):
        make_settings(LOG_LEVEL="loud")


# ── Error envelope ────────────────────────────────────────────────────────────

def test_unhandled_errors_keep_cors_headers_and_envelope(ctx):
    client, _ = ctx

    def explode():
        raise RuntimeError("boom")

    app.dependency_overrides[get_current_user] = explode
    origin = settings.cors_origins_list[0]
    res = client.get("/api/subjects", headers={"Origin": origin})
    assert res.status_code == 500
    assert res.headers["access-control-allow-origin"] == origin
    assert res.json()["error"]["code"] == "INTERNAL_SERVER_ERROR"
    assert res.headers["x-request-id"] == res.json()["error"]["request_id"]


def test_validation_errors_do_not_echo_submitted_values(ctx):
    client, _ = ctx
    res = client.post("/api/auth/login", json={"email": "nope", "password": {"secret": "hunter2"}})
    assert res.status_code == 422
    assert "hunter2" not in res.text
    assert {tuple(e["loc"]) for e in res.json()["error"]["details"]} == {("body", "email"), ("body", "password")}


# ── Material ingestion ────────────────────────────────────────────────────────

def upload(db, teacher, subject, storage, store, data=None, name="notes.docx"):
    return asyncio.run(ingestion.upload_material(
        db, teacher, subject.id, name, docx_bytes("Hello world") if data is None else data,
        storage=storage, pipeline=IngestionPipeline(qdrant=store, embedder=FakeEmbedder()),
    ))


def test_failed_ingestion_can_be_retried_from_the_stored_file(ctx):
    _, db = ctx
    teacher, _, subject = seed_class(db)
    storage = FakeStorage()
    with pytest.raises(HTTPException) as error:
        upload(db, teacher, subject, storage, FakeStore(fail=True))
    assert error.value.status_code == 502
    assert "secret-internal-host" not in error.value.detail

    material = db.query(Material).one()
    assert material.status == "failed"
    assert list(storage.objects) == [material.storage_path]

    store = FakeStore()
    retried = asyncio.run(ingestion.retry_material(
        db, teacher, material.id, storage=storage,
        pipeline=IngestionPipeline(qdrant=store, embedder=FakeEmbedder()),
    ))
    assert retried.status == "ready"
    assert len(store.points) == 1


def test_retry_with_missing_source_returns_to_failed(ctx):
    _, db = ctx
    teacher, _, subject = seed_class(db)
    material = make_material(db, subject, teacher, status="failed")
    with pytest.raises(HTTPException) as error:
        asyncio.run(ingestion.retry_material(db, teacher, material.id, storage=FakeStorage()))
    assert error.value.status_code == 409
    db.expire_all()
    assert db.get(Material, material.id).status == "failed"


def test_only_one_of_two_simultaneous_retries_proceeds(ctx):
    _, db = ctx
    teacher, _, subject = seed_class(db)
    material = make_material(db, subject, teacher, status="failed")
    stale_view = Material(
        id=material.id, teacher_id=teacher.id, status="failed", ingestion_version=material.ingestion_version
    )
    assert ingestion.start_retry(db, material, teacher) == 1
    with pytest.raises(HTTPException) as error:
        ingestion.start_retry(db, stale_view, teacher)
    assert error.value.status_code == 409


@pytest.mark.parametrize("data,message", [
    (b"not a real docx", "could not be read"), (docx_bytes(), "no extractable text"), (b"", "empty"),
])
def test_unreadable_files_are_422_with_a_clear_reason(ctx, data, message):
    _, db = ctx
    teacher, _, subject = seed_class(db)
    with pytest.raises(HTTPException) as error:
        upload(db, teacher, subject, FakeStorage(), FakeStore(), data=data)
    assert error.value.status_code == 422
    assert message in error.value.detail


def test_storage_failure_marks_the_material_failed(ctx):
    _, db = ctx
    teacher, _, subject = seed_class(db)
    with pytest.raises(HTTPException) as error:
        upload(db, teacher, subject, FakeStorage(fail_upload=True), FakeStore())
    assert error.value.status_code == 502 and "secret" not in error.value.detail
    assert db.query(Material).one().status == "failed"


def test_pipeline_notices_a_delete_made_by_another_session(ctx):
    _, db = ctx
    teacher, _, subject = seed_class(db)
    material = make_material(db, subject, teacher, status="processing")
    other = sessionmaker(bind=db.get_bind())()

    class DeletingEmbedder(FakeEmbedder):
        def embed(self, texts):
            other.query(Material).update({"status": "deleting"})
            other.commit()
            return super().embed(texts)

    material.file_type = "docx"
    db.commit()
    store = FakeStore()
    with pytest.raises(RuntimeError, match="stale"):
        IngestionPipeline(qdrant=store, embedder=DeletingEmbedder()).process(
            db, material.id, docx_bytes("Hello"), version=material.ingestion_version)
    assert store.points == {}
    other.close()


def test_partially_failed_delete_can_be_repeated(ctx):
    _, db = ctx
    teacher, _, subject = seed_class(db)
    material_id = make_material(db, subject, teacher).id
    with pytest.raises(HTTPException) as error:
        asyncio.run(ingestion.delete_material(
            db, teacher, material_id, storage=FakeStorage(fail_delete=True), qdrant=FakeStore()))
    assert error.value.status_code == 502
    asyncio.run(ingestion.delete_material(db, teacher, material_id, storage=FakeStorage(), qdrant=FakeStore()))
    assert db.query(Material).count() == 0


@pytest.mark.parametrize("name,expected", [
    ("Ünit #1 [draft]?.pdf", "Unit_1_draft.pdf"),
    ("../../etc/passwd.docx", "passwd.docx"),
    ("C:\\temp\\week 1.pptx", "week_1.pptx"),
    ("数学.pdf", "file.pdf"),
])
def test_storage_paths_use_only_safe_characters(name, expected):
    assert safe_storage_path("id", name) == f"materials/id/{expected}"


def test_signed_url_downloads_under_the_original_name():
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"signedURL": "/object/sign/b/p?token=t"})

    client = StorageClient(httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    url = asyncio.run(client.signed_url("p", download_name="Ünit & 1.pdf"))
    assert url.endswith("/storage/v1/object/sign/b/p?token=t&download=%C3%9Cnit%20%26%201.pdf")
    assert sent == [{"expiresIn": 300}]


def test_embedding_model_is_loaded_once_per_process(monkeypatch):
    import sys
    import types

    loads = []
    fake = types.SimpleNamespace(SentenceTransformer=lambda name: loads.append(name) or object())
    monkeypatch.setitem(sys.modules, "sentence_transformers", fake)
    monkeypatch.setattr(embedder_module, "_models", {})
    models = {id(embedder_module.LocalEmbedder("m").model) for _ in range(3)}
    assert loads == ["m"] and len(models) == 1


# ── Parsing and chunking ──────────────────────────────────────────────────────

def test_short_docx_paragraphs_share_a_chunk_and_keep_a_locator():
    documents = PARSERS["docx"](docx_bytes("Heading", "First point.", "Second point."))
    chunks = chunk_documents(documents, file_type="docx")
    assert [chunk.text for chunk in chunks] == ["Heading First point. Second point."]
    assert chunks[0].metadata["source_locator"] == {"type": "paragraph", "value": 1}


def test_long_docx_windows_overlap_and_point_at_their_first_paragraph():
    documents = [
        {"text": " ".join(f"p{p}w{w}" for w in range(100)),
         "metadata": {"source_locator": {"type": "paragraph", "value": p}}}
        for p in range(1, 11)
    ]
    chunks = chunk_documents(documents, file_type="docx")
    assert [c.metadata["source_locator"]["value"] for c in chunks] == [1, 4, 8]
    assert chunks[0].text.split()[-50:] == chunks[1].text.split()[:50]
    assert chunks[-1].text.endswith("p10w99")


def test_docx_tables_are_extracted_in_reading_order():
    documents = PARSERS["docx"](docx_bytes("Units", table=[["Force", "Newton"], ["Energy", "Joule"]]))
    assert documents[1]["text"] == "Force | Newton\nEnergy | Joule"
    assert documents[1]["metadata"]["source_locator"] == {"type": "table", "value": 1}


def test_pptx_reads_tables_groups_and_placeholders_without_position():
    from pptx import Presentation
    from pptx.util import Inches

    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[1])
    slide.shapes.title.text = "Inherited title"  # position inherited from the layout
    slide.shapes.add_textbox(Inches(1), Inches(1), Inches(2), Inches(1)).text_frame.text = "Placed box"
    table = slide.shapes.add_table(1, 2, Inches(1), Inches(3), Inches(4), Inches(1)).table
    table.cell(0, 0).text, table.cell(0, 1).text = "Mass", "kg"
    group = slide.shapes.add_group_shape()
    group.shapes.add_textbox(Inches(1), Inches(5), Inches(2), Inches(1)).text_frame.text = "Grouped text"
    buffer = BytesIO()
    presentation.save(buffer)
    text = PARSERS["pptx"](buffer.getvalue())[0]["text"]
    for expected in ("Inherited title", "Placed box", "Mass | kg", "Grouped text"):
        assert expected in text


# ── Qdrant (real client, in-memory mode) ──────────────────────────────────────

def test_generation_retrieval_covers_every_selected_material():
    store = QdrantStore(client=QdrantClient(":memory:"), collection="test")
    subject, close, far, unselected = (uuid.uuid4() for _ in range(4))
    points = [(close, i, [1.0, 0.01 * i]) for i in range(8)]
    points += [(far, i, [0.2, 1.0]) for i in range(2)]
    points += [(unselected, 0, [1.0, 0.0])]
    store.upsert(
        [vector for _, _, vector in points],
        [{"material_id": str(m), "subject_id": str(subject), "chunk_index": i} for m, i, _ in points],
        [point_id(m, i) for m, i, _ in points],
    )
    plain = {p.payload["material_id"] for p in store.query([1.0, 0.0], subject, [close, far], limit=4)}
    assert plain == {str(close)}  # why generation needs its own query

    result = store.query_per_material([1.0, 0.0], subject, [close, far], limit=4)
    assert [p.payload["material_id"] for p in result] == [str(close), str(far), str(close), str(far)]


def test_new_collections_get_payload_indexes(monkeypatch):
    store = QdrantStore(client=QdrantClient(":memory:"), collection="test")
    created = []
    monkeypatch.setattr(store.client, "create_payload_index", lambda **kwargs: created.append(kwargs["field_name"]))
    store.ensure_collection(2)
    store.ensure_collection(2)
    assert created == list(PAYLOAD_INDEXES)


def test_deleting_vectors_without_a_collection_is_not_an_error():
    QdrantStore(client=QdrantClient(":memory:"), collection="missing").delete_material(uuid.uuid4())


# ── Quizzes, flashcards, analytics ────────────────────────────────────────────

def test_quiz_topic_cannot_be_cleared_or_blank(ctx):
    client, db = ctx
    teacher, _, subject = seed_class(db)
    quiz = make_quiz(db, subject, teacher, status="draft")
    mock_auth(teacher)
    assert client.patch(f"/api/quizzes/{quiz.id}", json={"topic": None}).status_code == 422
    assert client.patch(f"/api/quizzes/{quiz.id}", json={"topic": "  "}).status_code == 422
    assert client.patch(f"/api/quizzes/{quiz.id}", json={"time_limit_seconds": None}).status_code == 200


def test_quiz_list_filters_by_subject_and_checks_membership(ctx):
    client, db = ctx
    teacher, student, physics = seed_class(db)
    chemistry, foreign = make_subject(db, "Chemistry"), make_subject(db, "Foreign")
    db.add(StudentSubject(subject_id=chemistry.id, student_id=student.id))
    db.commit()
    make_quiz(db, physics, teacher, topic="Motion")
    make_quiz(db, chemistry, teacher, topic="Bonds")
    mock_auth(student)
    topics = lambda **params: {q["topic"] for q in client.get("/api/quizzes", params=params).json()["data"]}
    assert topics() == {"Motion", "Bonds"}
    assert topics(subject_id=str(chemistry.id)) == {"Bonds"}
    assert client.get("/api/quizzes", params={"subject_id": str(foreign.id)}).status_code == 403


def test_questions_keep_their_authored_order(ctx):
    client, db = ctx
    teacher, _, subject = seed_class(db)
    mock_auth(teacher)
    texts = [f"Question {i}?" for i in range(12)]
    payload = quiz_payload(subject.id, questions=[question_payload(text) for text in texts])
    created = client.post("/api/quizzes", json=payload).json()["data"]
    order = lambda quiz_id: [q["question_text"] for q in client.get(f"/api/quizzes/{quiz_id}").json()["data"]["questions"]]
    assert order(created["id"]) == texts
    client.patch(f"/api/quizzes/{created['id']}", json={"questions": [question_payload(t) for t in reversed(texts)]})
    assert order(created["id"]) == texts[::-1]


def test_cards_are_returned_by_position(ctx):
    client, db = ctx
    _, student, subject = seed_class(db)
    deck = FlashcardDeck(student_id=student.id, subject_id=subject.id, title="Deck", source_material_ids=[])
    deck.cards = [Flashcard(front=f"c{i}", back="b", position=i) for i in (2, 0, 1)]
    db.add(deck)
    db.commit()
    mock_auth(student)
    cards = client.get(f"/api/flashcard-decks/{deck.id}/cards").json()["data"]
    assert [card["front"] for card in cards] == ["c0", "c1", "c2"]


def test_attempts_of_unenrolled_students_do_not_inflate_completion(ctx):
    import datetime

    client, db = ctx
    teacher, student, physics = seed_class(db)
    chemistry = make_subject(db, "Chemistry")
    db.add(SubjectTeacher(subject_id=chemistry.id, teacher_id=teacher.id))
    db.commit()
    former = make_user(db, "student", "former@examai.com")
    now = datetime.datetime.now(datetime.timezone.utc)
    motion = make_quiz(db, physics, teacher, topic="Motion")
    bonds = make_quiz(db, chemistry, teacher, topic="Bonds")
    make_attempt(db, motion, student, {}, 100, [], now)
    make_attempt(db, bonds, student, {}, 0, [], now)  # has since left Chemistry
    make_attempt(db, motion, former, {}, 0, [], now)  # has since left Physics

    mock_auth(teacher)
    analytics = client.get("/api/analytics", params={"quiz_id": str(motion.id)}).json()["data"]
    assert (analytics["attempt_count"], analytics["completion_pct"], analytics["avg_score"]) == (1, 100, 100)
    row, = client.get("/api/student-progress").json()["data"]["students"]
    assert (row["completion_pct"], row["avg_score"]) == (100, 100)
    stats = client.get("/api/teacher/dashboard-stats").json()["data"]
    assert (stats["active_students"], stats["avg_section_score"], len(stats["recent_activity"])) == (1, 100, 1)
    assert sum(band["count"] for band in stats["grade_distribution"]) == 1


def test_dashboard_refuses_a_subject_the_teacher_does_not_teach(ctx):
    client, db = ctx
    teacher, _, physics = seed_class(db)
    chemistry = make_subject(db, "Chemistry")
    db.commit()
    mock_auth(teacher)
    url = "/api/teacher/dashboard-stats"
    assert client.get(url, params={"subject_id": str(physics.id)}).status_code == 200
    assert client.get(url, params={"subject_id": str(chemistry.id)}).status_code == 403
