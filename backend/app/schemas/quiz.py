import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

QuizSource = Literal["manual", "ai_generated"]
QuizStatus = Literal["draft", "published"]
QuizDifficulty = Literal["easy", "medium", "hard"]

# Trimmed before the length check, so whitespace-only topics are rejected.
Topic = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]

MIN_OPTIONS = 2
MAX_OPTIONS = 8


def validate_question_shape(options: list[str], correct_option: str) -> tuple[list[str], str]:
    """Shared validation for manual input and AI structured output.
    Returns (normalized_options, normalized_correct_option) with whitespace
    stripped so downstream storage and grading use clean values."""
    normalized_options = [str(option).strip() for option in options]
    normalized_correct = correct_option.strip()
    if len(normalized_options) < MIN_OPTIONS:
        raise ValueError(f"Each question must have at least {MIN_OPTIONS} options")
    if len(normalized_options) > MAX_OPTIONS:
        raise ValueError(f"Each question can have at most {MAX_OPTIONS} options")
    if any(not option for option in normalized_options):
        raise ValueError("Options cannot be blank")
    if len(set(normalized_options)) != len(normalized_options):
        raise ValueError("Options must be unique")
    if normalized_correct not in normalized_options:
        raise ValueError("correct_option must be one of the options")
    return normalized_options, normalized_correct


class QuizQuestionInput(BaseModel):
    """A single question as supplied by a teacher (manual authoring or saving
    an AI draft). `correct_option` must equal exactly one of the options."""

    question_text: str = Field(min_length=3, max_length=2000)
    options: list[str] = Field(min_length=MIN_OPTIONS, max_length=MAX_OPTIONS)
    correct_option: str = Field(min_length=1, max_length=500)
    topic_tag: str | None = Field(default=None, max_length=200)
    difficulty: QuizDifficulty = "medium"

    @model_validator(mode="after")
    def validate_correct_option_in_options(self) -> "QuizQuestionInput":
        self.options, self.correct_option = validate_question_shape(self.options, self.correct_option)
        return self


class QuizCreateRequest(BaseModel):
    subject_id: UUID
    topic: Topic
    source: QuizSource = "manual"
    time_limit_seconds: int | None = Field(default=None, ge=1, le=10800)
    questions: list[QuizQuestionInput] = Field(min_length=1, max_length=50)


class QuizUpdateRequest(BaseModel):
    topic: Topic | None = None
    time_limit_seconds: int | None = Field(default=None, ge=1, le=10800)
    questions: list[QuizQuestionInput] | None = Field(default=None, min_length=1, max_length=50)

    @field_validator("topic", mode="after")
    @classmethod
    def topic_cannot_be_cleared(cls, value: str | None) -> str:
        # Runs only when the client sent the field; omitting it is fine.
        if value is None:
            raise ValueError("topic cannot be null")
        return value


class QuizGenerateRequest(BaseModel):
    subject_id: UUID
    material_ids: list[UUID] = Field(min_length=1, max_length=50)
    topic: Topic
    question_count: int = Field(default=10, ge=1, le=30)


# ── AI structured-output schema (defined first; it doubles as the prompt spec) ──

class QuizQuestionLLMItem(BaseModel):
    question_text: str = Field(min_length=3, max_length=2000)
    options: list[str] = Field(min_length=MIN_OPTIONS, max_length=MAX_OPTIONS)
    correct_option: str = Field(min_length=1, max_length=500)
    topic_tag: str | None = Field(default=None, max_length=200)
    difficulty: QuizDifficulty = "medium"

    @model_validator(mode="after")
    def validate_correct_option_in_options(self) -> "QuizQuestionLLMItem":
        self.options, self.correct_option = validate_question_shape(self.options, self.correct_option)
        return self


class QuizQuestionLLMOutput(BaseModel):
    questions: list[QuizQuestionLLMItem] = Field(min_length=1, max_length=30)


# ── Response schemas ──────────────────────────────────────────────────────────

class QuizQuestionOut(BaseModel):
    """Teacher/internal serialisation — includes the correct option."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    question_text: str
    options: list[str]
    correct_option: str
    topic_tag: str | None = None
    difficulty: str | None = None


class QuizQuestionStudentOut(BaseModel):
    """Student-facing serialisation — MUST NOT include `correct_option`.

    Used exclusively in student-facing quiz detail responses. The schema
    deliberately omits the field so a correct answer can never leak even if
    a future serializer starts from the ORM object."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    question_text: str
    options: list[str]
    topic_tag: str | None = None
    difficulty: str | None = None


class QuizSummaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    subject_id: UUID
    teacher_id: UUID
    teacher_name: str | None = None
    topic: str
    source: QuizSource
    status: QuizStatus
    time_limit_seconds: int | None = None
    question_count: int = 0
    created_at: datetime.datetime


class QuizTeacherDetailOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    subject_id: UUID
    teacher_id: UUID
    teacher_name: str | None = None
    topic: str
    source: QuizSource
    status: QuizStatus
    time_limit_seconds: int | None = None
    created_at: datetime.datetime
    questions: list[QuizQuestionOut]


class QuizStudentDetailOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    subject_id: UUID
    teacher_id: UUID
    teacher_name: str | None = None
    topic: str
    source: QuizSource
    status: QuizStatus
    time_limit_seconds: int | None = None
    question_count: int = 0
    created_at: datetime.datetime
    # Questions stay empty until the student starts: reading them first would
    # sidestep both the time limit and the rule that a seen quiz is frozen.
    started: bool = False
    questions: list[QuizQuestionStudentOut] = Field(default_factory=list)


class QuizSessionOut(QuizStudentDetailOut):
    """A started quiz: the questions plus what is needed to resume it."""

    answers: dict[str, str] = Field(default_factory=dict)
    seconds_left: int | None = None  # None for an untimed quiz


class QuizDraftQuestionOut(BaseModel):
    """A generated draft question, returned to the teacher for review. Not
    persisted; `id` is intentionally absent."""

    question_text: str
    options: list[str]
    correct_option: str
    topic_tag: str | None = None
    difficulty: str | None = None


class QuizGenerateResponse(BaseModel):
    questions: list[QuizDraftQuestionOut]


# ── Attempts ──────────────────────────────────────────────────────────────────

class QuizAttemptCreateRequest(BaseModel):
    quiz_id: UUID
    answers: dict[UUID, str] = Field(default_factory=dict, max_length=100)


class QuizProgressRequest(BaseModel):
    answers: dict[UUID, str] = Field(max_length=100)


class WeakTopicOut(BaseModel):
    topic: str
    accuracy: int  # percentage


class QuizAttemptQuestionResult(BaseModel):
    question_id: UUID
    question_text: str
    options: list[str]
    correct_option: str
    selected_option: str | None = None
    is_correct: bool


class QuizAttemptResponse(BaseModel):
    id: UUID
    quiz_id: UUID
    student_id: UUID
    quiz_title: str
    subject_name: str | None = None
    answers: dict[str, str]
    score: int  # percentage, computed server-side
    correct_count: int
    total_questions: int
    weak_topics: list[WeakTopicOut] = Field(default_factory=list)
    submitted_at: datetime.datetime
    questions: list[QuizAttemptQuestionResult] = Field(default_factory=list)
