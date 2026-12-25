"""Upload, chat and flashcards over HTTP: real parsers, chunker, pipeline and
Qdrant (in-memory); only the embedding model, Gemini and Storage are faked."""
import asyncio
import re
import zlib
from io import BytesIO
from uuid import UUID

import httpx
import pytest
from docx import Document
from fastapi.testclient import TestClient
from qdrant_client import QdrantClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth.dependencies import get_current_user
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models.flashcard import Flashcard, FlashcardDeck
from app.models.material import Material
from app.models.subject import StudentSubject, SubjectTeacher
from app.reindex import reindex
from app.services import material_ingestion_service
from app.services.flashcards import generate_service
from app.services.ingestion import pipeline
from app.services.rag import chat_service, retriever
from app.services.rag.citation import inline_markers
from app.utils.gemini_client import StructuredOutputError
from app.utils.qdrant_client import QdrantStore
from conftest import make_material, make_subject, make_user, mock_auth

DIMENSION = 512


class WordEmbedder:
    """Texts that share words get similar vectors; enough to rank by topic."""

    def __init__(self, *_):
        pass

    def token_counts(self, words):
        return [1] * len(words)

    def embed(self, texts):
        vectors = []
        for text in texts:
            vector = [0.0] * DIMENSION
            for word in re.findall(r"[a-z]+", text.lower()):
                vector[zlib.crc32(word.encode()) % DIMENSION] += 1.0
            vector[0] += 0.01  # never all zeros
            vectors.append(vector)
        return vectors


class FakeLLM:
    """Replies with the queued outputs in turn; exceptions are raised."""

    def __init__(self):
        self.replies = []
        self.prompts = []

    def generate_json(self, prompt, schema):
        self.prompts.append(prompt)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        try:
            return schema.model_validate(reply)
        except Exception as exc:
            raise StructuredOutputError(str(exc), str(reply)) from exc


class FakeStorage:
    objects = {}
    fail = False

    async def upload(self, path, data, content_type):
        if self.fail:
            raise httpx.ConnectError("down")
        self.objects[path] = data

    async def download(self, path):
        if path not in self.objects:
            request = httpx.Request("GET", "http://storage")
            raise httpx.HTTPStatusError("missing", request=request, response=httpx.Response(404, request=request))
        return self.objects[path]

    async def delete(self, path):
        self.objects.pop(path, None)


class School:
    def __init__(self, client, db, llm, store):
        self.client, self.db, self.llm, self.store = client, db, llm, store
        self.teacher = make_user(db, "teacher", "teacher@examai.com")
        self.teacher.name = "Dr. Curie"
        self.student = make_user(db, "student", "student@examai.com")
        self.subject = make_subject(db)
        db.add_all([
            SubjectTeacher(subject_id=self.subject.id, teacher_id=self.teacher.id),
            StudentSubject(subject_id=self.subject.id, student_id=self.student.id),
        ])
        db.commit()

    def upload(self, *paragraphs, name="notes.docx", data=None, subject_id=None):
        mock_auth(self.teacher)
        if data is None:
            document = Document()
            for paragraph in paragraphs:
                document.add_paragraph(paragraph)
            buffer = BytesIO()
            document.save(buffer)
            data = buffer.getvalue()
        return self.client.post("/api/materials", files={"file": (name, data)},
                                data={"subject_id": str(subject_id or self.subject.id)})

    def upload_ok(self, *paragraphs, **kwargs):
        res = self.upload(*paragraphs, **kwargs)
        assert res.status_code == 202, res.text
        return res.json()["data"]["id"]

    def ask(self, question, material_ids, *replies):
        mock_auth(self.student)
        self.llm.replies = list(replies)
        return self.client.post("/api/chat", json={
            "subject_id": str(self.subject.id), "selected_material_ids": material_ids, "question": question,
        })

    def make_deck(self, material_ids, *replies, count=2, **extra):
        mock_auth(self.student)
        self.llm.replies = list(replies)
        return self.client.post("/api/flashcard-decks", json={
            "subject_id": str(self.subject.id), "material_ids": material_ids, "card_count": count, **extra,
        })


@pytest.fixture
def school(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False)

    def override_get_db():
        with factory() as session:
            yield session

    llm, store = FakeLLM(), QdrantStore(client=QdrantClient(":memory:"), collection="test")
    monkeypatch.setattr(store, "ensure_payload_indexes", lambda: None)  # a no-op in memory, and it warns
    FakeStorage.objects, FakeStorage.fail = {}, False
    for module in (pipeline, retriever, material_ingestion_service):
        monkeypatch.setattr(module, "get_qdrant_store", lambda: store)
    for module in (pipeline, retriever):
        monkeypatch.setattr(module, "LocalEmbedder", WordEmbedder)
    for module in (chat_service, generate_service):
        monkeypatch.setattr(module, "GeminiClient", lambda: llm)
    monkeypatch.setattr(material_ingestion_service, "StorageClient", FakeStorage)

    app.dependency_overrides[get_db] = override_get_db
    db = factory()
    yield School(TestClient(app, raise_server_exceptions=False), db, llm, store)
    db.close()
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_current_user, None)


def cards(count):
    return {"cards": [{"front": f"Q{i}", "back": f"A{i}"} for i in range(count)]}


# ── Upload ────────────────────────────────────────────────────────────────────

def test_upload_stores_the_file_and_makes_it_ready(school):
    res = school.upload("Radium was discovered in 1898.")
    data = res.json()["data"]
    assert (res.status_code, data["status"], data["file_type"]) == (202, "ready", "docx")
    assert data["teacher_name"] == "Dr. Curie"
    assert "storage_path" not in data
    assert len(FakeStorage.objects) == 1


@pytest.mark.parametrize("name,data,status", [
    ("notes.txt", b"plain", 415),
    ("notes", b"plain", 415),
    ("empty.pdf", b"", 422),
    ("broken.pdf", b"not a pdf", 422),
])
def test_unusable_uploads_are_refused(school, name, data, status):
    res = school.upload(name=name, data=data)
    assert res.status_code == status
    assert res.json()["error"]["message"]


def test_students_and_foreign_teachers_cannot_upload(school):
    other = make_subject(school.db, "Chemistry")
    assert school.upload("text", subject_id=other.id).status_code == 403
    mock_auth(school.student)
    res = school.client.post("/api/materials", files={"file": ("a.pdf", b"x")}, data={"subject_id": str(school.subject.id)})
    assert res.status_code == 403
    assert school.db.query(Material).count() == 0


def test_storage_failure_leaves_a_failed_material(school):
    FakeStorage.fail = True
    assert school.upload("text").status_code == 502
    assert [m.status for m in school.db.query(Material)] == ["failed"]


# ── Chat ──────────────────────────────────────────────────────────────────────

def test_answer_is_cited_with_teacher_file_and_place(school):
    material_id = school.upload_ok("Photosynthesis happens in chloroplasts.")
    res = school.ask("Where does photosynthesis happen?", [material_id],
                     {"answer_text": "In chloroplasts [1].", "source_markers": [1]})
    assert res.status_code == 200, res.text
    assert res.json()["data"] == {
        "answer_text": "In chloroplasts [1].",
        "citations": [{
            "marker": 1, "teacher_name": "Dr. Curie", "material_filename": "notes.docx",
            "material_id": material_id, "source_locator": {"type": "paragraph", "value": 1},
        }],
        "grounded": True,
    }
    assert "Photosynthesis happens in chloroplasts." in school.llm.prompts[0]


def test_only_selected_materials_reach_the_model(school):
    chosen = school.upload_ok("Enzymes speed up reactions.", name="chosen.docx")
    school.upload_ok("Enzymes secret answer key.", name="other.docx")
    school.ask("What do enzymes do?", [chosen], {"answer_text": "Speed up reactions [1].", "source_markers": [1]})
    assert "speed up reactions" in school.llm.prompts[0]
    assert "secret answer key" not in school.llm.prompts[0]


def test_invented_source_marker_is_sent_back_once(school):
    material_id = school.upload_ok("Water boils at 100 degrees.")
    res = school.ask("When does water boil?", [material_id],
                     {"answer_text": "At 100 [7].", "source_markers": [7]},
                     {"answer_text": "At 100 [1].", "source_markers": [1]})
    assert res.status_code == 200
    assert [c["marker"] for c in res.json()["data"]["citations"]] == [1]
    assert "invalid source markers: [7]" in school.llm.prompts[1]


def test_marker_only_in_the_text_still_yields_its_citation(school):
    material_id = school.upload_ok("Water boils at 100 degrees.")
    data = school.ask("When does water boil?", [material_id],
                      {"answer_text": "At 100 degrees [1]. See also arr[1] and [9].", "source_markers": []}).json()["data"]
    assert [c["marker"] for c in data["citations"]] == [1]
    assert data["grounded"] is True


@pytest.mark.parametrize("text,expected", [
    ("Yes [1][2]. Also (see [3]).", [1, 2, 3]),
    ("Index arr[1], `[1]`, dp = [1] * n, return [1], f([1]).", []),
    ("```python\nx = foo([1])\n[2]\n``` as shown [3]", [3]),
])
def test_inline_markers_ignore_code(text, expected):
    assert inline_markers(text) == expected


def test_answer_without_any_source_is_flagged(school):
    material_id = school.upload_ok("Water boils at 100 degrees.")
    data = school.ask("Who won in 1998?", [material_id],
                      {"answer_text": "France won arr[1] times.", "source_markers": []}).json()["data"]
    assert (data["citations"], data["grounded"]) == ([], False)


def test_citation_names_the_current_teacher_after_a_transfer(school):
    material_id = school.upload_ok("Water boils at 100 degrees.")
    successor = make_user(school.db, "teacher", "new@examai.com")
    successor.name = "Dr. Meitner"
    school.db.query(Material).update({"teacher_id": successor.id})
    school.db.commit()
    res = school.ask("When does water boil?", [material_id], {"answer_text": "At 100 [1].", "source_markers": [1]})
    assert res.json()["data"]["citations"][0]["teacher_name"] == "Dr. Meitner"


def test_answer_service_failure_is_a_502_without_internals(school):
    material_id = school.upload_ok("Water boils at 100 degrees.")
    res = school.ask("When does water boil?", [material_id],
                     RuntimeError("key AIza-secret rejected"), RuntimeError("key AIza-secret rejected"))
    assert res.status_code == 502
    assert "AIza" not in res.text


def test_chat_refuses_foreign_unready_and_unenrolled(school):
    db = school.db
    other_subject = make_subject(db, "Chemistry")
    foreign = make_material(db, other_subject, school.teacher)
    unready = make_material(db, school.subject, school.teacher, status="processing")
    for material in (foreign, unready):
        assert school.ask("Any question?", [str(material.id)]).status_code == 403
    school.student = make_user(db, "student", "outsider@examai.com")
    assert school.ask("Any question?", [str(unready.id)]).status_code == 403
    assert school.llm.prompts == []


def test_material_without_vectors_answers_without_calling_the_model(school):
    material_id = school.upload_ok("Some text.")
    school.store.delete_material(material_id)
    res = school.ask("Any question?", [material_id])
    assert res.status_code == 200
    assert res.json()["data"]["citations"] == []
    assert school.llm.prompts == []


# ── Flashcards ────────────────────────────────────────────────────────────────

def test_generated_deck_is_saved_in_order_and_private(school):
    material_id = school.upload_ok("Mitosis has four phases.")
    res = school.make_deck([material_id], cards(2), title="Mitosis")
    assert res.status_code == 201, res.text
    deck = res.json()["data"]
    assert [c["front"] for c in deck["cards"]] == ["Q0", "Q1"]
    assert (deck["title"], deck["source_material_ids"]) == ("Mitosis", [material_id])

    card_url = f"/api/flashcards/{deck['cards'][0]['id']}"
    assert school.client.patch(card_url, json={"mastery_state": "mastered"}).status_code == 200
    assert school.client.patch(card_url, json={"mastery_state": "nonsense"}).status_code == 422
    listed = school.client.get("/api/flashcard-decks").json()["data"]
    assert [c["mastery_state"] for c in listed[0]["cards"]] == ["mastered", "new"]

    mock_auth(make_user(school.db, "student", "nosy@examai.com"))
    assert school.client.get(f"/api/flashcard-decks/{deck['id']}").status_code == 404
    assert school.client.patch(card_url, json={"mastery_state": "new"}).status_code == 404
    assert school.client.get("/api/flashcard-decks").json()["data"] == []


def test_wrong_card_count_is_retried_then_refused_without_saving(school):
    material_id = school.upload_ok("Mitosis has four phases.")
    assert school.make_deck([material_id], cards(1), cards(2)).status_code == 201
    assert "Expected 2 cards, got 1" in school.llm.prompts[-1]
    assert school.make_deck([material_id], cards(1), cards(3)).status_code == 502
    assert school.db.query(FlashcardDeck).count() == 1
    assert school.db.query(Flashcard).count() == 2


def test_deck_from_material_without_vectors_is_a_409(school):
    material_id = school.upload_ok("Some text.")
    school.store.delete_material(material_id)
    assert school.make_deck([material_id]).status_code == 409


# ── Re-indexing ───────────────────────────────────────────────────────────────

def run_reindex(school, **kwargs):
    factory = sessionmaker(bind=school.db.get_bind(), autoflush=False)
    return asyncio.run(reindex(factory, storage=FakeStorage(), pipeline=pipeline.IngestionPipeline(), **kwargs))


def test_reindex_rebuilds_vectors_and_survives_missing_files(school):
    material_id = school.upload_ok("Radium was discovered in 1898.")
    make_material(school.db, school.subject, school.teacher)  # like seeded rows: no stored file
    make_material(school.db, school.subject, school.teacher, status="failed")
    school.store.delete_material(material_id)

    assert run_reindex(school) == {"done": 1, "no_file": 1, "failed": 0}
    school.ask("When was radium discovered?", [material_id], {"answer_text": "1898 [1].", "source_markers": [1]})
    assert "Radium was discovered in 1898." in school.llm.prompts[0]


def test_failed_reindex_leaves_the_material_usable(school):
    material_id = school.upload_ok("Radium was discovered in 1898.")
    for path in FakeStorage.objects:
        FakeStorage.objects[path] = b"corrupted"
    assert run_reindex(school, material_id=UUID(material_id)) == {"done": 0, "no_file": 0, "failed": 1}
    school.db.expire_all()
    assert school.db.get(Material, UUID(material_id)).status == "ready"
