from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session, joinedload

from app.models.quiz import Quiz, QuizAttempt, QuizQuestion, QuizSession
from app.models.user import User
from app.schemas.quiz import QuizCreateRequest, QuizQuestionInput, QuizUpdateRequest
from app.services.subject_service import check_subject_access, get_user_subjects

_IMMUTABLE_MESSAGE = (
    "Students have already started this quiz, so it can no longer be changed "
    "or deleted."
)


def _get_quiz(db: Session, quiz_id: UUID, *, for_update: bool = False, for_share: bool = False) -> Quiz:
    query = db.query(Quiz).filter(Quiz.id == quiz_id)
    if for_update or for_share:
        query = query.populate_existing().with_for_update(read=for_share)
    quiz = query.first()
    if not quiz:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Quiz not found")
    return quiz


def has_been_started(db: Session, quiz_id: UUID) -> bool:
    return (
        db.query(QuizSession.quiz_id).filter(QuizSession.quiz_id == quiz_id).first() is not None
        # Seeded attempts and ones from before sessions existed have no session.
        or db.query(QuizAttempt.id).filter(QuizAttempt.quiz_id == quiz_id).first() is not None
    )


def _require_author(db: Session, user: User, quiz_id: UUID) -> Quiz:
    """Return the quiz after verifying the user is a teacher of its subject
    AND the authoring teacher (mirrors the material owner-only edit rule).
    The row stays locked until commit, so a student cannot start the quiz
    between the editable check and the change."""
    quiz = _get_quiz(db, quiz_id, for_update=True)
    check_subject_access(db, quiz.subject_id, user)
    if user.id != quiz.teacher_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access forbidden. You can only edit your own quizzes.",
        )
    return quiz


def _require_editable(db: Session, quiz: Quiz) -> None:
    """A quiz is frozen as soon as one student has started it (HTTP 409)."""
    if has_been_started(db, quiz.id):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_IMMUTABLE_MESSAGE)


# ── Listing / retrieval ───────────────────────────────────────────────────────

def _scoped_subject_ids(db: Session, user: User, subject_id: UUID | None) -> list[UUID]:
    """The requested subject (403 without membership) or all of the user's."""
    if subject_id is not None:
        return [check_subject_access(db, subject_id, user).id]
    return [s.id for s in get_user_subjects(db, user)]


def list_teacher_quizzes(db: Session, user: User, subject_id: UUID | None = None) -> list[Quiz]:
    subject_ids = _scoped_subject_ids(db, user, subject_id)
    if not subject_ids:
        return []
    return (
        db.query(Quiz)
        .options(joinedload(Quiz.questions), joinedload(Quiz.teacher))
        .filter(Quiz.subject_id.in_(subject_ids))
        .order_by(Quiz.created_at.desc())
        .all()
    )


def list_student_quizzes(db: Session, user: User, subject_id: UUID | None = None) -> list[Quiz]:
    subject_ids = _scoped_subject_ids(db, user, subject_id)
    if not subject_ids:
        return []
    return (
        db.query(Quiz)
        .options(joinedload(Quiz.questions), joinedload(Quiz.teacher))
        .filter(Quiz.subject_id.in_(subject_ids), Quiz.status == "published")
        .order_by(Quiz.created_at.desc())
        .all()
    )


def get_teacher_quiz(db: Session, user: User, quiz_id: UUID) -> Quiz:
    """A teacher can view any quiz in a subject they teach (including drafts
    and co-teachers' quizzes); edits remain author-only."""
    quiz = _get_quiz(db, quiz_id)
    check_subject_access(db, quiz.subject_id, user)
    return quiz


def get_student_quiz(db: Session, user: User, quiz_id: UUID, *, for_share: bool = False) -> Quiz:
    """A student sees only published quizzes in subjects they are enrolled in.
    Drafts are hidden with 404 (after the 403 membership gate). ``for_share``
    holds off the teacher's edits until commit."""
    quiz = _get_quiz(db, quiz_id, for_share=for_share)
    check_subject_access(db, quiz.subject_id, user)
    if quiz.status != "published":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Quiz not found")
    return quiz


# ── Teacher mutation flows ────────────────────────────────────────────────────

def _build_questions(questions: list[QuizQuestionInput]) -> list[QuizQuestion]:
    return [QuizQuestion(position=i, **q.model_dump()) for i, q in enumerate(questions)]


def create_draft(db: Session, user: User, request: QuizCreateRequest) -> Quiz:
    check_subject_access(db, request.subject_id, user)
    quiz = Quiz(
        subject_id=request.subject_id,
        teacher_id=user.id,
        topic=request.topic,
        source=request.source,
        status="draft",
        time_limit_seconds=request.time_limit_seconds,
    )
    quiz.questions = _build_questions(request.questions)
    db.add(quiz)
    db.commit()
    db.refresh(quiz)
    return quiz


def update_draft(db: Session, user: User, quiz_id: UUID, request: QuizUpdateRequest) -> Quiz:
    quiz = _require_author(db, user, quiz_id)
    _require_editable(db, quiz)
    update_data = request.model_dump(exclude_unset=True)
    if "topic" in update_data:
        quiz.topic = update_data["topic"]
    if "time_limit_seconds" in update_data:
        quiz.time_limit_seconds = update_data["time_limit_seconds"]
    if "questions" in update_data and request.questions is not None:
        quiz.questions.clear()
        quiz.questions = _build_questions(request.questions)
    db.add(quiz)
    db.commit()
    db.refresh(quiz)
    return quiz


def delete_quiz(db: Session, user: User, quiz_id: UUID) -> None:
    quiz = _require_author(db, user, quiz_id)
    _require_editable(db, quiz)
    db.delete(quiz)
    db.commit()


def publish_quiz(db: Session, user: User, quiz_id: UUID) -> Quiz:
    quiz = _require_author(db, user, quiz_id)
    if quiz.status == "published":
        return quiz  # idempotent publish (client retries)
    if not quiz.questions:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot publish a quiz with no questions.",
        )
    quiz.status = "published"
    db.add(quiz)
    db.commit()
    db.refresh(quiz)
    return quiz
