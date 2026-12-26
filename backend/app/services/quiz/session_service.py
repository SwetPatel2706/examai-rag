"""Starting a quiz, saving answers along the way, and the time limit."""
import datetime
import math
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.quiz import Quiz, QuizAttempt, QuizQuestion, QuizSession
from app.models.user import User
from app.services.quiz.manual_service import get_student_quiz

# The browser submits when its countdown ends; allow for that request's travel
# time and a retry before treating it as late.
SUBMIT_GRACE_SECONDS = 30


def normalize_answers(question_map: dict[str, QuizQuestion], answers: dict[str, str]) -> dict[str, str]:
    """Validate every answer references a real question and a valid option."""
    normalized: dict[str, str] = {}
    for question_id, selected in answers.items():
        question = question_map.get(str(question_id))
        if question is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Answer references an unknown question: {question_id}",
            )
        if selected not in question.options:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Answer for question {question_id} is not one of its options",
            )
        normalized[str(question_id)] = selected
    return normalized


def get_session(db: Session, quiz_id: UUID, student_id: UUID) -> QuizSession | None:
    return db.get(QuizSession, (quiz_id, student_id))


def start_quiz(db: Session, student: User, quiz_id: UUID) -> tuple[Quiz, QuizSession]:
    """Open the student's session, or return the one already running."""
    student_id = student.id
    quiz = get_student_quiz(db, student, quiz_id, for_share=True)
    if _has_submitted(db, quiz_id, student_id):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="You have already submitted this quiz.")
    session = get_session(db, quiz_id, student_id)
    if session is None:
        session = QuizSession(quiz_id=quiz_id, student_id=student_id, answers={})
        db.add(session)
        try:
            db.commit()
        except IntegrityError:  # opened twice at once
            db.rollback()
            session = get_session(db, quiz_id, student_id)
            if session is None:
                raise
    return quiz, session


def save_progress(db: Session, student: User, quiz_id: UUID, answers: dict[str, str]) -> None:
    quiz = get_student_quiz(db, student, quiz_id)
    session = get_session(db, quiz_id, student.id)
    if session is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Start the quiz before answering it.")
    if _has_submitted(db, quiz_id, student.id):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="You have already submitted this quiz.")
    if is_overdue(quiz, session):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="The time for this quiz is up.")
    session.answers = normalize_answers({str(q.id): q for q in quiz.questions}, answers)
    db.commit()


def has_opened(db: Session, student: User, quiz_id: UUID) -> bool:
    return get_session(db, quiz_id, student.id) is not None or _has_submitted(db, quiz_id, student.id)


def seconds_left(quiz: Quiz, session: QuizSession) -> int | None:
    if not quiz.time_limit_seconds:
        return None
    return max(0, math.ceil(quiz.time_limit_seconds - _elapsed_seconds(session)))


def is_overdue(quiz: Quiz, session: QuizSession) -> bool:
    if not quiz.time_limit_seconds:
        return False
    return _elapsed_seconds(session) > quiz.time_limit_seconds + SUBMIT_GRACE_SECONDS


def _elapsed_seconds(session: QuizSession) -> float:
    started = session.started_at
    if started.tzinfo is None:  # SQLite drops the timezone
        started = started.replace(tzinfo=datetime.timezone.utc)
    return (datetime.datetime.now(datetime.timezone.utc) - started).total_seconds()


def _has_submitted(db: Session, quiz_id: UUID, student_id: UUID) -> bool:
    return (
        db.query(QuizAttempt.id)
        .filter(QuizAttempt.quiz_id == quiz_id, QuizAttempt.student_id == student_id)
        .first()
        is not None
    )
