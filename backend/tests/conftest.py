"""Shared test helpers for the ExamAI backend suite.

The in-memory SQLite DB setup and the ``get_db``/``get_current_user``
dependency overrides are intentionally *not* here: each test module manages
its own ``ctx`` fixture so overrides never leak across modules.
"""
import os
import uuid

# Set before anything imports app.config: environment variables win over
# .env.local, so the suite runs without one and can never reach live services.
os.environ.update({
    "APP_ENV": "test",
    "SUPABASE_URL": "http://localhost:54321",
    "SUPABASE_ANON_KEY": "test-anon-key",
    "SUPABASE_SERVICE_ROLE_KEY": "test-service-role-key",
    "DATABASE_URL": "postgresql://test:test@localhost/test",
    "SUPABASE_STORAGE_BUCKET": "test-bucket",
    "QDRANT_URL": "http://localhost:6333",
    "QDRANT_API_KEY": "test-api-key",
    "GEMINI_API_KEY": "test-gemini-key",
    "GEMINI_MODEL": "test-model",
    "CORS_ORIGINS": "http://localhost:5173",
    "SEED_PASSWORD": "",
})

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.models.material import Material
from app.models.quiz import Quiz, QuizAttempt, QuizQuestion
from app.models.subject import StudentSubject, Subject, SubjectTeacher
from app.models.user import User
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.auth.dependencies import get_current_user
from app.auth.rate_limits import ALL_LIMITERS


@event.listens_for(Engine, "connect")
def _enforce_sqlite_foreign_keys(dbapi_connection, _record):
    """SQLite ignores foreign keys (and ON DELETE CASCADE) unless asked, which
    hid constraint failures that Postgres raises in production."""
    if type(dbapi_connection).__module__.startswith("sqlite3"):
        dbapi_connection.execute("PRAGMA foreign_keys=ON")


@pytest.fixture(autouse=True)
def _fresh_rate_limits():
    """The counters are process-wide; one test must not use up another's."""
    for limiter in ALL_LIMITERS:
        limiter.reset()


def mock_auth(user: User):
    app.dependency_overrides[get_current_user] = lambda: user


def make_user(db, role: str, email: str) -> User:
    user = User(id=uuid.uuid4(), email=email, role=role, name=email)
    db.add(user)
    db.commit()
    return user


def make_subject(db, name: str = "Physics") -> Subject:
    subject = Subject(name=name)
    db.add(subject)
    db.commit()
    return subject


def make_quiz(db, subject: Subject, teacher: User, status: str = "published", topic: str = "Kinematics", source: str = "manual") -> Quiz:
    quiz = Quiz(
        subject_id=subject.id,
        teacher_id=teacher.id,
        topic=topic,
        source=source,
        status=status,
        time_limit_seconds=600,
    )
    quiz.questions = [
        QuizQuestion(
            question_text="What is 2+2?",
            options=["3", "4", "5", "6"],
            correct_option="4",
            topic_tag="Arithmetic",
            difficulty="easy",
        )
    ]
    db.add(quiz)
    db.commit()
    return quiz


def start_quiz(client, quiz: Quiz) -> dict:
    """Open the quiz as the signed-in student, as the quiz page does."""
    res = client.post(f"/api/quizzes/{quiz.id}/start")
    assert res.status_code == 200, res.text
    return res.json()["data"]


def make_attempt(db, quiz: Quiz, student: User, answers, score: int, weak_topics, submitted_at) -> QuizAttempt:
    attempt = QuizAttempt(
        quiz_id=quiz.id,
        student_id=student.id,
        answers=answers,
        score=score,
        weak_topics=weak_topics,
        submitted_at=submitted_at,
    )
    db.add(attempt)
    db.commit()
    return attempt


def make_material(db, subject: Subject, teacher: User, filename: str = "notes.pdf", status: str = "ready") -> Material:
    material = Material(
        id=uuid.uuid4(),
        subject_id=subject.id,
        teacher_id=teacher.id,
        filename=filename,
        file_type="pdf",
        storage_path=f"materials/{filename}",
        status=status,
        display_name=None,
        notes=None,
    )
    db.add(material)
    db.commit()
    return material


def question_payload(text: str = "What is 2+2?", options=None, correct: str = "4", topic: str = "Arithmetic", difficulty: str = "easy") -> dict:
    return {
        "question_text": text,
        "options": options or ["3", "4", "5", "6"],
        "correct_option": correct,
        "topic_tag": topic,
        "difficulty": difficulty,
    }


def quiz_payload(subject_id, topic: str = "Math Basics", source: str = "manual", time_limit: int = 600, questions=None) -> dict:
    return {
        "subject_id": str(subject_id),
        "topic": topic,
        "source": source,
        "time_limit_seconds": time_limit,
        "questions": questions
        or [
            question_payload(),
            question_payload("What is 3+3?", ["5", "6", "7", "8"], "6", "Arithmetic", "medium"),
        ],
    }


@pytest.fixture
def ctx():
    """(client, session) on a fresh in-memory database."""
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
    """A teacher and a student in one subject."""
    teacher = make_user(db, "teacher", "t@examai.com")
    student = make_user(db, "student", "s@examai.com")
    subject = make_subject(db)
    db.add_all([
        SubjectTeacher(subject_id=subject.id, teacher_id=teacher.id),
        StudentSubject(subject_id=subject.id, student_id=student.id),
    ])
    db.commit()
    return teacher, student, subject
