import datetime
from typing import Annotated, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints

# Trimmed before the length check, so whitespace-only names are rejected.
DisplayName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
ManageableRole = Literal["teacher", "student"]


class AdminUserCreate(BaseModel):
    email: EmailStr
    name: DisplayName
    role: ManageableRole
    password: str = Field(min_length=8, max_length=128)


class AdminUserUpdate(BaseModel):
    name: Optional[DisplayName] = None
    role: Optional[ManageableRole] = None


class AdminUserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str
    role: str
    name: str
    created_at: datetime.datetime


class AdminContentTransfer(BaseModel):
    teacher_id: UUID  # the new owner
    subject_id: Optional[UUID] = None  # None: every subject


class AdminSubjectCreate(BaseModel):
    name: DisplayName


class AdminSubjectUpdate(BaseModel):
    name: DisplayName


class AdminMembershipCreate(BaseModel):
    teacher_id: Optional[UUID] = None
    student_id: Optional[UUID] = None
