"""Ownership of a teacher's materials and quizzes.

Both tables reference their teacher with ON DELETE RESTRICT, so a teacher can
only leave once somebody else owns what they made. Otherwise removing an account
would erase the results students earned on its quizzes.
"""
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.material import Material
from app.models.quiz import Quiz
from app.models.subject import Subject, SubjectTeacher
from app.models.user import User


def owned_content(db: Session, teacher_id: UUID) -> list[dict]:
    """Material and quiz counts per subject, for subjects where there are any."""
    counts: dict[UUID, dict] = {}
    for field, model in (("materials", Material), ("quizzes", Quiz)):
        rows = (
            db.query(model.subject_id, func.count(model.id))
            .filter(model.teacher_id == teacher_id)
            .group_by(model.subject_id)
        )
        for subject_id, count in rows:
            counts.setdefault(subject_id, {"materials": 0, "quizzes": 0})[field] = count
    if not counts:
        return []
    names = db.query(Subject.id, Subject.name).filter(Subject.id.in_(counts)).order_by(Subject.name)
    return [{"subject_id": str(sid), "subject_name": name, **counts[sid]} for sid, name in names]


def require_no_content(db: Session, teacher: User) -> None:
    """409 while the teacher still owns anything."""
    content = owned_content(db, teacher.id)
    if content:
        materials = sum(item["materials"] for item in content)
        quizzes = sum(item["quizzes"] for item in content)
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"{teacher.name} still owns {_count(materials, 'material')} and {_count(quizzes, 'quiz', 'quizzes')}. "
            "Transfer them to another teacher first.",
        )


def transfer_content(db: Session, source: User, target: User, subject_id: UUID | None = None) -> dict:
    """Make *target* the owner of everything *source* made (in one subject, or
    in all). The new owner is assigned to the subjects involved, since only a
    subject's teacher can manage its content. Commits."""
    subject_ids = [
        UUID(item["subject_id"]) for item in owned_content(db, source.id)
        if subject_id is None or item["subject_id"] == str(subject_id)
    ]
    moved = {}
    for field, model in (("materials", Material), ("quizzes", Quiz)):
        moved[field] = (
            db.query(model)
            .filter(model.teacher_id == source.id, model.subject_id.in_(subject_ids))
            .update({"teacher_id": target.id}, synchronize_session=False)
        )
    assigned = {
        row.subject_id for row in db.query(SubjectTeacher.subject_id).filter(SubjectTeacher.teacher_id == target.id)
    }
    db.add_all(SubjectTeacher(subject_id=sid, teacher_id=target.id) for sid in subject_ids if sid not in assigned)
    db.commit()
    return moved


def _count(number: int, singular: str, plural: str | None = None) -> str:
    return f"{number} {singular if number == 1 else plural or singular + 's'}"
