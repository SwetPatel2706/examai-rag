"""Behaviour when a dependency misbehaves, and what the logs say about it."""
import datetime
import logging

import httpx
import pytest
from fastapi import HTTPException
from google.genai.errors import ClientError, ServerError
from pydantic import BaseModel
from sqlalchemy import event

from app.models.flashcard import Flashcard, FlashcardDeck
from app.models.quiz import QuizAttempt
from app.services.material_ingestion_service import start_retry
from app.services.rag.chat_service import ChatService
from app.services.rag.retriever import MaterialRetriever
from app.utils import retry
from app.utils.gemini_client import GeminiClient
from app.utils.logging import ContextFormatter, request_id_var
from conftest import make_material, make_quiz, mock_auth, seed_class


class Reply(BaseModel):
    value: int


class ScriptedLLM:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.prompts = []

    def generate_json(self, prompt, schema):
        self.prompts.append(prompt)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


@pytest.fixture
def waits(monkeypatch):
    waited = []
    monkeypatch.setattr(retry.time, "sleep", waited.append)
    return waited


def rate_limited(delay):
    return ClientError(429, {"error": {
        "status": "RESOURCE_EXHAUSTED", "message": "Quota exceeded",
        "details": [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": delay}],
    }})


def generate(llm):
    return retry.generate_json_with_retry(llm, "PROMPT", Reply, http_error_detail="Service failed.")


# ── Gemini ────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("error,wait", [
    (rate_limited("3s"), 3.0),
    (ServerError(503, {"error": {"status": "UNAVAILABLE", "message": "overloaded"}}), 1.0),
    (httpx.ReadTimeout("slow"), 1.0),
])
def test_temporary_failure_repeats_the_same_prompt(waits, error, wait):
    llm = ScriptedLLM(error, Reply(value=1))
    assert generate(llm).value == 1
    assert llm.prompts == ["PROMPT", "PROMPT"]
    assert waits == [wait]


def test_long_rate_limit_is_reported_as_busy_without_waiting(waits):
    llm = ScriptedLLM(rate_limited("41s"))
    with pytest.raises(HTTPException) as caught:
        generate(llm)
    assert (caught.value.status_code, caught.value.headers) == (503, {"Retry-After": "60"})
    assert waits == []


def test_permanent_failure_is_not_retried_and_is_logged(waits, caplog):
    rejected = ClientError(400, {"error": {"status": "INVALID_ARGUMENT", "message": "API key not valid"}})
    llm = ScriptedLLM(rejected)
    with caplog.at_level(logging.WARNING, logger="app"), pytest.raises(HTTPException) as caught:
        generate(llm)
    assert (caught.value.status_code, caught.value.detail) == (502, "Service failed.")
    assert (len(llm.prompts), waits) == (1, [])
    assert "400 INVALID_ARGUMENT: API key not valid" in caplog.text


def test_invalid_output_is_logged_without_its_content(waits, caplog):
    class Models:
        def generate_content(self, **_):
            return type("Response", (), {"text": '{"value": "SECRET ANSWER"}'})()

    llm = GeminiClient(client=type("Client", (), {"models": Models()})())
    with caplog.at_level(logging.WARNING, logger="app"), pytest.raises(HTTPException) as caught:
        generate(llm)
    assert caught.value.status_code == 502
    assert "value: int_parsing" in caplog.text
    assert "SECRET" not in caplog.text


def test_no_database_connection_is_held_during_external_calls(ctx):
    _, db = ctx
    teacher, student, subject = seed_class(db)
    material = make_material(db, subject, teacher)
    in_transaction = []

    class Embedder:
        def embed(self, texts):
            in_transaction.append(db.in_transaction())
            return [[1.0]]

    class Store:
        def query(self, *_, **__):
            payload = {"material_id": str(material_id), "chunk_text": "text", "source_locator": {"type": "page", "value": 1}}
            return [type("Point", (), {"payload": payload})()]

    class LLM:
        def generate_json(self, prompt, schema):
            in_transaction.append(db.in_transaction())
            return schema(answer_text="yes [1]", source_markers=[1])

    material_id = material.id
    service = ChatService(retriever=MaterialRetriever(qdrant=Store(), embedder=Embedder()), llm=LLM())
    assert service.answer(db, student, subject.id, [material_id], "Any question?").grounded
    assert in_transaction == [False, False]


# ── Interrupted ingestion ─────────────────────────────────────────────────────

def test_only_a_stalled_run_can_be_retried_while_processing(ctx):
    client, db = ctx
    teacher, _, subject = seed_class(db)
    material = make_material(db, subject, teacher, status="processing")
    now = datetime.datetime.now(datetime.timezone.utc)
    mock_auth(teacher)

    # Uploaded long ago, but the current run has only just begun.
    material.uploaded_at = now - datetime.timedelta(days=1)
    material.processing_started_at = now
    db.commit()
    assert client.get(f"/api/materials/{material.id}/status").json()["data"]["stalled"] is False
    with pytest.raises(HTTPException) as caught:
        start_retry(db, material, teacher)
    assert caught.value.status_code == 409

    material.processing_started_at = now - datetime.timedelta(minutes=20)
    db.commit()
    assert client.get("/api/materials").json()["data"]["items"][0]["stalled"] is True
    version = material.ingestion_version
    assert start_retry(db, material, teacher) == version + 1
    db.expire_all()
    assert material.stalled is False  # the new run has its own clock


# ── Logs ──────────────────────────────────────────────────────────────────────

def test_log_lines_carry_the_request_id_and_context():
    record = logging.LogRecord("app.x", logging.ERROR, "", 0, "Failed", (), None)
    record.material_id = "m1"
    token = request_id_var.set("req-1")
    try:
        line = ContextFormatter("[%(request_id)s] %(message)s%(context)s").format(record)
    finally:
        request_id_var.reset(token)
    assert line == "[req-1] Failed (material_id=m1)"


def test_request_id_reaches_code_running_in_the_threadpool(ctx, monkeypatch):
    client, db = ctx
    teacher, _, subject = seed_class(db)
    seen = []
    from app.routes import subjects
    original = subjects.check_subject_access
    monkeypatch.setattr(subjects, "check_subject_access",
                        lambda *args: (seen.append(request_id_var.get()), original(*args))[1])
    mock_auth(teacher)
    response = client.get(f"/api/subjects/{subject.id}")
    assert seen == [response.headers["X-Request-ID"]]


# ── Query counts ──────────────────────────────────────────────────────────────

def test_list_endpoints_use_the_same_number_of_queries_for_any_length(ctx):
    client, db = ctx
    teacher, student, subject = seed_class(db)
    mock_auth(student)
    statements = []
    listener = lambda *args: statements.append(args[2])  # noqa: E731
    event.listen(db.get_bind(), "before_cursor_execute", listener)

    def queries(url):
        db.expire_all()
        statements.clear()
        assert client.get(url).status_code == 200
        return len(statements)

    def add_rows():
        quiz = make_quiz(db, subject, teacher)
        db.add(QuizAttempt(quiz_id=quiz.id, student_id=student.id, answers={}, score=0, weak_topics=[]))
        deck = FlashcardDeck(student_id=student.id, subject_id=subject.id, title="Deck", source_material_ids=[])
        deck.cards = [Flashcard(front="Q", back="A")]
        db.add(deck)
        db.commit()

    add_rows()
    urls = ("/api/students/me/attempts", "/api/flashcard-decks")
    before = [queries(url) for url in urls]
    for _ in range(4):
        add_rows()
    after = [queries(url) for url in urls]
    event.remove(db.get_bind(), "before_cursor_execute", listener)
    assert after == before
