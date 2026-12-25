import uuid
import datetime
from sqlalchemy import Column, String, DateTime, ForeignKey, Integer, JSON, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship, backref
from app.db.session import Base

class Quiz(Base):
    __tablename__ = "quizzes"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    subject_id = Column(UUID(as_uuid=True), ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False, index=True)
    # RESTRICT: deleting a teacher must never take students' results with it.
    teacher_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True)
    topic = Column(String, nullable=False)
    source = Column(String, nullable=False)  # "manual" | "ai_generated"
    status = Column(String, default="draft", nullable=False)  # "draft" | "published"
    time_limit_seconds = Column(Integer, nullable=True)  # optional per-quiz time limit
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.datetime.now(datetime.timezone.utc), nullable=False)

    # Relationships
    subject = relationship("Subject", backref="quizzes")
    teacher = relationship("User", backref="quizzes_created")

class QuizQuestion(Base):
    __tablename__ = "quiz_questions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    quiz_id = Column(UUID(as_uuid=True), ForeignKey("quizzes.id", ondelete="CASCADE"), nullable=False, index=True)
    # Stable dataset identifier assigned by the seeder (quiz topic + position).
    # Reconciliation matches on this key so editing a seeded question's text
    # updates the row in place instead of replacing it (which would orphan
    # QuizAttempt.answers referencing the old question id). NULL for
    # non-seeded (teacher-authored / AI-generated) questions.
    seed_key = Column(String, nullable=True)
    # Authored order. Primary keys are random UUIDs and Postgres returns rows
    # in no guaranteed order, so the order has to be stored.
    position = Column(Integer, nullable=False, default=0, server_default="0")
    question_text = Column(String, nullable=False)
    options = Column(JSON, nullable=False)  # JSON list of options
    correct_option = Column(String, nullable=False)
    topic_tag = Column(String, nullable=True)
    difficulty = Column(String, nullable=True)

    quiz = relationship("Quiz", backref=backref("questions", cascade="all, delete-orphan", order_by="(QuizQuestion.position, QuizQuestion.id)"))

class QuizSession(Base):
    """A student's sitting of a quiz, from opening it until the attempt.

    Its existence freezes the quiz (students must all get the same questions),
    ``started_at`` anchors the time limit, and ``answers`` is the autosave that
    is graded when a submission arrives after the time is up.
    """
    __tablename__ = "quiz_sessions"

    quiz_id = Column(UUID(as_uuid=True), ForeignKey("quizzes.id", ondelete="CASCADE"), primary_key=True)
    student_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True)
    answers = Column(JSON, nullable=False, default=dict)  # same shape as QuizAttempt.answers
    started_at = Column(DateTime(timezone=True), default=lambda: datetime.datetime.now(datetime.timezone.utc), nullable=False)


class QuizAttempt(Base):
    __tablename__ = "quiz_attempts"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    quiz_id = Column(UUID(as_uuid=True), ForeignKey("quizzes.id", ondelete="CASCADE"), nullable=False)
    student_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    answers = Column(JSON, nullable=False)  # JSON mapping question_id -> selected option
    score = Column(Integer, nullable=False)  # percentage 0-100, computed server-side
    weak_topics = Column(JSON, nullable=True)  # [{topic, accuracy}]
    submitted_at = Column(DateTime(timezone=True), default=lambda: datetime.datetime.now(datetime.timezone.utc), nullable=False)

    # One attempt per student per quiz — this constraint is load-bearing for
    # duplicate-submission idempotency (a retried insert conflicts and the
    # service maps it back to the existing attempt).
    __table_args__ = (
        UniqueConstraint("quiz_id", "student_id", name="uq_quiz_attempt_student"),
    )

    quiz = relationship("Quiz", backref=backref("attempts", cascade="all, delete-orphan"))
    student = relationship("User", backref="quiz_attempts")
