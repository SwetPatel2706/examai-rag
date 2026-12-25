"""Protection of students' work: quiz sessions, frozen quizzes, and what happens
to a teacher's content when the teacher leaves."""
import datetime
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth.dependencies import get_current_user
from app.auth.supabase_client import supabase_auth
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models.material import Material
from app.models.quiz import Quiz, QuizAttempt, QuizSession
from app.models.subject import StudentSubject, SubjectTeacher
from app.models.user import User
from conftest import make_attempt, make_material, make_quiz, make_subject, make_user, mock_auth, start_quiz


@pytest.fixture
def ctx(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False)

    def override_get_db():
        with factory() as session:
            yield session

    async def fake_delete(user_id):
        return None

    monkeypatch.setattr(supabase_auth, "admin_delete_user", fake_delete)
    app.dependency_overrides[get_db] = override_get_db
    db = factory()
    yield TestClient(app, raise_server_exceptions=False), db
    db.close()
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture
def school(ctx):
    client, db = ctx
    teacher = make_user(db, "teacher", "t@examai.com")
    student = make_user(db, "student", "s@examai.com")
    subject = make_subject(db)
    db.add_all([
        SubjectTeacher(subject_id=subject.id, teacher_id=teacher.id),
        StudentSubject(subject_id=subject.id, student_id=student.id),
    ])
    db.commit()
    quiz = make_quiz(db, subject, teacher)
    return client, db, teacher, student, subject, quiz


def submit(client, quiz, option):
    answers = {} if option is None else {str(quiz.questions[0].id): option}
    return client.post("/api/quiz-attempts", json={"quiz_id": str(quiz.id), "answers": answers})


def save(client, quiz, option):
    return client.patch(f"/api/quizzes/{quiz.id}/session", json={"answers": {str(quiz.questions[0].id): option}})


def rewind(db, quiz, student, seconds):
    """Make the session look as if it was started *seconds* ago."""
    session = db.get(QuizSession, (quiz.id, student.id), populate_existing=True)
    session.started_at = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(seconds=seconds)
    db.commit()


# ── Sessions ──────────────────────────────────────────────────────────────────

def test_questions_are_withheld_until_the_quiz_is_started(school):
    client, _, _, student, _, quiz = school
    mock_auth(student)
    before = client.get(f"/api/quizzes/{quiz.id}").json()["data"]
    assert (before["started"], before["questions"], before["question_count"]) == (False, [], 1)

    started = start_quiz(client, quiz)
    assert started["questions"][0]["question_text"]
    assert "correct_option" not in started["questions"][0]
    assert 0 < started["seconds_left"] <= quiz.time_limit_seconds
    assert client.get(f"/api/quizzes/{quiz.id}").json()["data"]["started"] is True


def test_resuming_keeps_the_clock_and_the_saved_answers(school):
    client, db, _, student, _, quiz = school
    mock_auth(student)
    start_quiz(client, quiz)
    assert save(client, quiz, "4").status_code == 200
    rewind(db, quiz, student, 500)

    resumed = start_quiz(client, quiz)
    assert resumed["answers"] == {str(quiz.questions[0].id): "4"}
    assert 95 <= resumed["seconds_left"] <= 100


def test_late_submission_is_graded_on_the_answers_saved_in_time(school):
    client, db, _, student, _, quiz = school
    mock_auth(student)
    start_quiz(client, quiz)
    save(client, quiz, "3")  # wrong
    rewind(db, quiz, student, quiz.time_limit_seconds + 60)

    assert start_quiz(client, quiz)["seconds_left"] == 0
    assert save(client, quiz, "4").status_code == 409
    result = submit(client, quiz, "4").json()["data"]
    assert result["score"] == 0
    assert result["answers"] == {str(quiz.questions[0].id): "3"}


def test_submission_just_after_the_deadline_still_counts(school):
    client, db, _, student, _, quiz = school
    mock_auth(student)
    start_quiz(client, quiz)
    rewind(db, quiz, student, quiz.time_limit_seconds + 5)
    assert submit(client, quiz, "4").json()["data"]["score"] == 100


def test_untimed_quiz_never_runs_out(school):
    client, db, _, student, _, quiz = school
    quiz.time_limit_seconds = None
    db.commit()
    mock_auth(student)
    assert start_quiz(client, quiz)["seconds_left"] is None
    rewind(db, quiz, student, 10 * 24 * 3600)
    assert submit(client, quiz, "4").json()["data"]["score"] == 100


def test_submitting_or_saving_needs_a_started_quiz(school):
    client, db, _, student, _, quiz = school
    mock_auth(student)
    assert submit(client, quiz, "4").status_code == 409
    assert save(client, quiz, "4").status_code == 409
    assert db.query(QuizAttempt).count() == 0


def test_nothing_changes_after_submission(school):
    client, _, _, student, _, quiz = school
    mock_auth(student)
    start_quiz(client, quiz)
    first = submit(client, quiz, "4").json()["data"]
    assert client.post(f"/api/quizzes/{quiz.id}/start").status_code == 409
    assert save(client, quiz, "3").status_code == 409
    assert submit(client, quiz, "3").json()["data"] == first


def test_saved_answers_are_validated(school):
    client, _, _, student, _, quiz = school
    mock_auth(student)
    start_quiz(client, quiz)
    assert save(client, quiz, "not an option").status_code == 400


def test_outsiders_cannot_start_and_drafts_stay_hidden(school):
    client, db, teacher, student, subject, quiz = school
    mock_auth(make_user(db, "student", "other@examai.com"))
    assert client.post(f"/api/quizzes/{quiz.id}/start").status_code == 403
    mock_auth(student)
    draft = make_quiz(db, subject, teacher, status="draft")
    assert client.post(f"/api/quizzes/{draft.id}/start").status_code == 404


# ── Frozen quizzes ────────────────────────────────────────────────────────────

def test_quiz_freezes_when_the_first_student_starts(school):
    client, _, teacher, student, _, quiz = school
    mock_auth(teacher)
    assert client.patch(f"/api/quizzes/{quiz.id}", json={"topic": "Fixed typo"}).status_code == 200
    mock_auth(student)
    start_quiz(client, quiz)
    mock_auth(teacher)
    assert client.patch(f"/api/quizzes/{quiz.id}", json={"topic": "Too late"}).status_code == 409
    assert client.delete(f"/api/quizzes/{quiz.id}").status_code == 409


# ── Teachers leaving ──────────────────────────────────────────────────────────

@pytest.fixture
def leaving(school):
    client, db, teacher, student, subject, quiz = school
    make_attempt(db, quiz, student, {}, 80, [], datetime.datetime.now(datetime.timezone.utc))
    material = make_material(db, subject, teacher)
    successor = make_user(db, "teacher", "new@examai.com")
    mock_auth(make_user(db, "admin", "admin@examai.com"))
    return client, db, teacher, successor, subject, quiz, material


def test_teacher_with_content_can_neither_be_deleted_nor_demoted(leaving):
    client, db, teacher, _, _, _, _ = leaving
    res = client.delete(f"/api/admin/users/{teacher.id}")
    assert res.status_code == 409
    assert "1 material and 1 quiz" in res.json()["error"]["message"]
    assert client.patch(f"/api/admin/users/{teacher.id}", json={"role": "student"}).status_code == 409
    db.expire_all()
    assert db.get(User, teacher.id).role == "teacher"
    assert db.query(QuizAttempt).count() == 1


def test_database_itself_refuses_to_delete_an_owner(leaving):
    _, db, teacher, _, _, _, _ = leaving
    with pytest.raises(IntegrityError):
        db.query(User).filter(User.id == teacher.id).delete(synchronize_session=False)
    db.rollback()


def test_transfer_then_delete_keeps_results_and_makes_successor_a_member(leaving):
    client, db, teacher, successor, subject, quiz, material = leaving
    content = client.get(f"/api/admin/users/{teacher.id}/content").json()["data"]
    assert content == [{"subject_id": str(subject.id), "subject_name": subject.name, "materials": 1, "quizzes": 1}]

    res = client.post(f"/api/admin/users/{teacher.id}/transfer-content", json={"teacher_id": str(successor.id)})
    assert res.json()["data"] == {"materials": 1, "quizzes": 1}
    assert client.get(f"/api/admin/users/{teacher.id}/content").json()["data"] == []
    assert client.delete(f"/api/admin/users/{teacher.id}").status_code == 200

    db.expire_all()
    assert db.get(Quiz, quiz.id).teacher_id == successor.id
    assert db.get(Material, material.id).teacher_id == successor.id
    assert db.query(QuizAttempt).count() == 1
    assert db.query(SubjectTeacher).filter_by(subject_id=subject.id, teacher_id=successor.id).count() == 1


def test_transfer_can_be_limited_to_one_subject(leaving):
    client, db, teacher, successor, subject, _, _ = leaving
    other = make_subject(db, "Chemistry")
    make_quiz(db, other, teacher, status="draft")
    res = client.post(f"/api/admin/users/{teacher.id}/transfer-content",
                      json={"teacher_id": str(successor.id), "subject_id": str(other.id)})
    assert res.json()["data"] == {"materials": 0, "quizzes": 1}
    left = client.get(f"/api/admin/users/{teacher.id}/content").json()["data"]
    assert [item["subject_id"] for item in left] == [str(subject.id)]


def test_transfer_needs_a_different_teacher(leaving):
    client, db, teacher, _, _, _, _ = leaving
    url = f"/api/admin/users/{teacher.id}/transfer-content"
    student = make_user(db, "student", "x@examai.com")
    for target in (teacher.id, student.id, uuid.uuid4()):
        assert client.post(url, json={"teacher_id": str(target)}).status_code == 400
