"""Simplest admin endpoints: CRUD for teachers/students and subjects + membership.

All routes are gated on ``require_admin``. Users provisioned here get both a
Supabase Auth account (so they can log in immediately) and a local DB profile
sharing the same UUID — mirroring ``seed.py:provision_user``.
"""

import logging
import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.dependencies import require_admin
from app.auth.supabase_client import supabase_auth
from app.db.session import get_db
from app.models.material import Material
from app.models.subject import StudentSubject, Subject, SubjectTeacher
from app.models.user import User
from app.schemas.admin import (
    AdminContentTransfer,
    AdminMembershipCreate,
    AdminSubjectCreate,
    AdminSubjectUpdate,
    AdminUserCreate,
    AdminUserResponse,
    AdminUserUpdate,
)
from app.schemas.common import StandardResponse
from app.schemas.subject import SubjectResponse
from app.services.content_transfer_service import owned_content, require_no_content, transfer_content
from app.services.material_ingestion_service import MaterialAsset, cleanup_material_assets
from app.utils.sql import like_pattern

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/admin", tags=["Admin"])

MANAGEABLE_ROLES = ("teacher", "student")
EMAIL_TAKEN = "A user with this email already exists"


def _commit_unique(db: Session, conflict_detail: str) -> None:
    """Commit, reporting a lost uniqueness race as 409 like the pre-check does."""
    try:
        db.commit()
    except IntegrityError as e:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, conflict_detail) from e


def _material_assets(db: Session, *criteria) -> list[MaterialAsset]:
    """Files/vectors the database cascade cannot reach; read before deleting."""
    return [(m.id, m.storage_path) for m in db.query(Material.id, Material.storage_path).filter(*criteria)]


def _get_managed_user_or_404(db: Session, user_id: uuid.UUID) -> User:
    user = db.query(User).filter(User.id == user_id).first()
    if not user or user.role not in MANAGEABLE_ROLES:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    return user


# ── Users ────────────────────────────────────────────────────────────────────

@router.get("/users", response_model=StandardResponse)
def list_users(
    role: str | None = Query(None),
    search: str | None = Query(None),
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """List teachers/students (never admins) with optional role + search filter."""
    if role is not None and role not in MANAGEABLE_ROLES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "role must be 'teacher' or 'student'")
    query = db.query(User).filter(User.role.in_(MANAGEABLE_ROLES))
    if role:
        query = query.filter(User.role == role)
    if search:
        like = like_pattern(search)
        query = query.filter(User.email.ilike(like, escape="\\") | User.name.ilike(like, escape="\\"))
    total = query.count()
    users = query.order_by(User.created_at.desc(), User.id).offset((page - 1) * size).limit(size).all()
    items = [AdminUserResponse.model_validate(u).model_dump(mode="json") for u in users]
    pages = (total + size - 1) // size
    return StandardResponse.ok(data={"items": items, "total": total, "page": page, "pages": pages, "size": size})


@router.get("/users/{user_id}", response_model=StandardResponse)
def get_user(
    user_id: uuid.UUID,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    user = _get_managed_user_or_404(db, user_id)
    return StandardResponse.ok(data=AdminUserResponse.model_validate(user).model_dump(mode="json"))


@router.post("/users", response_model=StandardResponse, status_code=status.HTTP_201_CREATED)
async def create_user(
    body: AdminUserCreate,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    email = body.email.lower().strip()
    if await run_in_threadpool(db.query(User).filter(User.email == email).first):
        raise HTTPException(status.HTTP_409_CONFLICT, EMAIL_TAKEN)
    try:
        sb_user = await supabase_auth.admin_create_user(email, body.password)
    except ValueError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from e
    except Exception as e:
        logger.warning("Supabase admin_create_user failed: %s %s", type(e).__name__, e)
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Failed to create auth account") from e
    try:
        user_uuid = uuid.UUID(sb_user["id"])
    except (KeyError, ValueError, TypeError) as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Auth provider returned an invalid user id") from e
    already_existed = bool(sb_user.get("already_existed"))
    if already_existed:
        # The auth account outlived its profile. Adopt it, but only if it is
        # truly unclaimed, and apply the password the admin just chose.
        if await run_in_threadpool(db.get, User, user_uuid):
            raise HTTPException(status.HTTP_409_CONFLICT, "This auth account already belongs to another user")
        try:
            await supabase_auth.admin_set_password(str(user_uuid), body.password)
        except Exception as e:
            logger.warning("Supabase admin_set_password failed: %s %s", type(e).__name__, e)
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Failed to update the existing auth account") from e
    user = User(id=user_uuid, email=email, name=body.name, role=body.role)
    try:
        created = await run_in_threadpool(_insert_user, db, user)
    except Exception:
        if already_existed:
            raise  # never delete an account this request did not create
        try:
            await supabase_auth.admin_delete_user(str(user_uuid))
        except Exception as cleanup_error:
            logger.warning(
                "Supabase admin_delete_user cleanup failed for %s: %s %s",
                user_uuid, type(cleanup_error).__name__, cleanup_error,
            )
        raise
    return StandardResponse.ok(data=created)


def _insert_user(db: Session, user: User) -> dict:
    db.add(user)
    _commit_unique(db, EMAIL_TAKEN)
    db.refresh(user)
    return AdminUserResponse.model_validate(user).model_dump(mode="json")


@router.patch("/users/{user_id}", response_model=StandardResponse)
def update_user(
    user_id: uuid.UUID,
    body: AdminUserUpdate,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    user = _get_managed_user_or_404(db, user_id)
    if body.name is not None:
        user.name = body.name
    if body.role is not None and body.role != user.role:
        # A role change invalidates the previous role's memberships: a
        # teacher-turned-student must lose their subject assignments (and
        # vice versa), otherwise stale rows leak across role semantics.
        previous_role = user.role
        if previous_role == "teacher":
            require_no_content(db, user)
        user.role = body.role
        if previous_role == "teacher":
            db.query(SubjectTeacher).filter_by(teacher_id=user_id).delete(synchronize_session=False)
        else:
            db.query(StudentSubject).filter_by(student_id=user_id).delete(synchronize_session=False)
    db.commit()
    db.refresh(user)
    return StandardResponse.ok(data=AdminUserResponse.model_validate(user).model_dump(mode="json"))


@router.delete("/users/{user_id}", response_model=StandardResponse)
async def delete_user(
    user_id: uuid.UUID,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if user_id == admin.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Admins cannot delete their own account")
    await run_in_threadpool(_delete_profile, db, user_id)
    try:
        await supabase_auth.admin_delete_user(str(user_id))
    except Exception as e:
        # Local row is already gone; don't fail the request over the remote
        # cleanup, just log so an operator can reconcile in Supabase.
        logger.warning("Supabase admin_delete_user failed for %s: %s %s", user_id, type(e).__name__, e)
    return StandardResponse.ok(data={"message": "User deleted"})


def _delete_profile(db: Session, user_id: uuid.UUID) -> None:
    user = _get_managed_user_or_404(db, user_id)
    if user.role == "teacher":
        require_no_content(db, user)
    # Bulk delete: the remaining foreign keys to users.id are ON DELETE
    # CASCADE, so memberships and a student's own work go with the row.
    try:
        db.query(User).filter(User.id == user_id).delete(synchronize_session=False)
        db.commit()
    except IntegrityError as e:  # content added since the check
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, "This teacher has just added content. Transfer it to another teacher first."
        ) from e


@router.get("/users/{user_id}/content", response_model=StandardResponse)
def get_user_content(
    user_id: uuid.UUID,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """What a teacher owns, per subject."""
    return StandardResponse.ok(data=owned_content(db, _get_managed_user_or_404(db, user_id).id))


@router.post("/users/{user_id}/transfer-content", response_model=StandardResponse)
def transfer_user_content(
    user_id: uuid.UUID,
    body: AdminContentTransfer,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Hand a teacher's materials and quizzes over to another teacher."""
    source = _get_managed_user_or_404(db, user_id)
    target = _get_managed_user_or_400(db, body.teacher_id, "teacher")
    if source.id == target.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Choose a different teacher")
    return StandardResponse.ok(data=transfer_content(db, source, target, body.subject_id))


# ── Subjects ─────────────────────────────────────────────────────────────────

@router.get("/subjects", response_model=StandardResponse)
def list_subjects(
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """List ALL subjects (unlike GET /api/subjects which is membership-filtered)."""
    subjects = db.query(Subject).order_by(Subject.name).all()
    data = [SubjectResponse.model_validate(s).model_dump(mode="json") for s in subjects]
    return StandardResponse.ok(data=data)


@router.post("/subjects", response_model=StandardResponse, status_code=status.HTTP_201_CREATED)
def create_subject(
    body: AdminSubjectCreate,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    name = body.name
    if db.query(Subject).filter(Subject.name == name).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "A subject with this name already exists")
    subject = Subject(name=name)
    db.add(subject)
    _commit_unique(db, "A subject with this name already exists")
    db.refresh(subject)
    return StandardResponse.ok(data=SubjectResponse.model_validate(subject).model_dump(mode="json"))


@router.patch("/subjects/{subject_id}", response_model=StandardResponse)
def update_subject(
    subject_id: uuid.UUID,
    body: AdminSubjectUpdate,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    subject = db.query(Subject).filter(Subject.id == subject_id).first()
    if not subject:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Subject not found")
    name = body.name
    dup = db.query(Subject).filter(Subject.name == name, Subject.id != subject_id).first()
    if dup:
        raise HTTPException(status.HTTP_409_CONFLICT, "A subject with this name already exists")
    subject.name = name
    _commit_unique(db, "A subject with this name already exists")
    db.refresh(subject)
    return StandardResponse.ok(data=SubjectResponse.model_validate(subject).model_dump(mode="json"))


@router.delete("/subjects/{subject_id}", response_model=StandardResponse)
def delete_subject(
    subject_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    _get_subject_or_404(db, subject_id)
    assets = _material_assets(db, Material.subject_id == subject_id)
    # Bulk delete so the ON DELETE CASCADE foreign keys do the work. An ORM
    # delete would first null out subject_id on materials/quizzes/decks,
    # which is NOT NULL, and fail for any subject with content.
    db.query(Subject).filter(Subject.id == subject_id).delete(synchronize_session=False)
    db.commit()
    background_tasks.add_task(cleanup_material_assets, assets)
    return StandardResponse.ok(data={"message": "Subject deleted"})


# ── Membership ───────────────────────────────────────────────────────────────

def _get_subject_or_404(db: Session, subject_id: uuid.UUID) -> Subject:
    subject = db.query(Subject).filter(Subject.id == subject_id).first()
    if not subject:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Subject not found")
    return subject


def _get_managed_user_or_400(db: Session, user_id: uuid.UUID, expected_role: str) -> User:
    user = db.query(User).filter(User.id == user_id).first()
    if not user or user.role != expected_role:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"User is not a {expected_role}",
        )
    return user


@router.post("/subjects/{subject_id}/teachers", response_model=StandardResponse)
def assign_teacher(
    subject_id: uuid.UUID,
    body: AdminMembershipCreate,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    _get_subject_or_404(db, subject_id)
    if not body.teacher_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "teacher_id is required")
    _get_managed_user_or_400(db, body.teacher_id, "teacher")
    exists = db.query(SubjectTeacher).filter_by(subject_id=subject_id, teacher_id=body.teacher_id).first()
    if not exists:
        db.add(SubjectTeacher(subject_id=subject_id, teacher_id=body.teacher_id))
        _commit_unique(db, "The membership changed at the same time. Please try again.")
    return StandardResponse.ok(data={"message": "Teacher assigned"})


@router.delete("/subjects/{subject_id}/teachers/{teacher_id}", response_model=StandardResponse)
def unassign_teacher(
    subject_id: uuid.UUID,
    teacher_id: uuid.UUID,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    _get_subject_or_404(db, subject_id)
    row = db.query(SubjectTeacher).filter_by(subject_id=subject_id, teacher_id=teacher_id).first()
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Assignment not found")
    db.delete(row)
    db.commit()
    return StandardResponse.ok(data={"message": "Teacher unassigned"})


@router.post("/subjects/{subject_id}/students", response_model=StandardResponse)
def enroll_student(
    subject_id: uuid.UUID,
    body: AdminMembershipCreate,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    _get_subject_or_404(db, subject_id)
    if not body.student_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "student_id is required")
    _get_managed_user_or_400(db, body.student_id, "student")
    exists = db.query(StudentSubject).filter_by(subject_id=subject_id, student_id=body.student_id).first()
    if not exists:
        db.add(StudentSubject(subject_id=subject_id, student_id=body.student_id))
        _commit_unique(db, "The membership changed at the same time. Please try again.")
    return StandardResponse.ok(data={"message": "Student enrolled"})


@router.delete("/subjects/{subject_id}/students/{student_id}", response_model=StandardResponse)
def unenroll_student(
    subject_id: uuid.UUID,
    student_id: uuid.UUID,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    _get_subject_or_404(db, subject_id)
    row = db.query(StudentSubject).filter_by(subject_id=subject_id, student_id=student_id).first()
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Enrollment not found")
    db.delete(row)
    db.commit()
    return StandardResponse.ok(data={"message": "Student unenrolled"})


# ── Drill-down ───────────────────────────────────────────────────────────────

@router.get("/users/{user_id}/subjects", response_model=StandardResponse)
def get_user_subjects(
    user_id: uuid.UUID,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Subjects a teacher is assigned to / a student is enrolled in."""
    user = _get_managed_user_or_404(db, user_id)
    if user.role == "teacher":
        subjects = (
            db.query(Subject)
            .join(SubjectTeacher, Subject.id == SubjectTeacher.subject_id)
            .filter(SubjectTeacher.teacher_id == user_id)
            .order_by(Subject.name)
            .all()
        )
    else:
        subjects = (
            db.query(Subject)
            .join(StudentSubject, Subject.id == StudentSubject.subject_id)
            .filter(StudentSubject.student_id == user_id)
            .order_by(Subject.name)
            .all()
        )
    data = [SubjectResponse.model_validate(s).model_dump(mode="json") for s in subjects]
    return StandardResponse.ok(data=data)


@router.get("/subjects/{subject_id}/members", response_model=StandardResponse)
def get_subject_members(
    subject_id: uuid.UUID,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Teachers assigned to and students enrolled in a subject."""
    _get_subject_or_404(db, subject_id)
    teachers = (
        db.query(User)
        .join(SubjectTeacher, User.id == SubjectTeacher.teacher_id)
        .filter(SubjectTeacher.subject_id == subject_id)
        .order_by(User.name)
        .all()
    )
    students = (
        db.query(User)
        .join(StudentSubject, User.id == StudentSubject.student_id)
        .filter(StudentSubject.subject_id == subject_id)
        .order_by(User.name)
        .all()
    )
    return StandardResponse.ok(data={
        "teachers": [AdminUserResponse.model_validate(t).model_dump(mode="json") for t in teachers],
        "students": [AdminUserResponse.model_validate(s).model_dump(mode="json") for s in students],
    })
