import uuid
import datetime
from sqlalchemy import Column, String, DateTime, ForeignKey, Integer
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from app.db.session import Base

# Ingestion runs inside the upload request and takes a minute or two at most.
STALLED_AFTER = datetime.timedelta(minutes=15)


class Material(Base):
    __tablename__ = "materials"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    subject_id = Column(UUID(as_uuid=True), ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False, index=True)
    teacher_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True)
    filename = Column(String, nullable=False)
    file_type = Column(String, nullable=False)  # e.g., "pdf", "pptx", "docx"
    storage_path = Column(String, nullable=False)
    status = Column(String, default="processing", nullable=False)  # processing|ready|failed|deleting
    ingestion_version = Column(Integer, default=0, nullable=False)

    # When the current ingestion run began.
    processing_started_at = Column(DateTime(timezone=True), nullable=True)

    # Metadata editable by teacher
    display_name = Column(String, nullable=True)
    notes = Column(String, nullable=True)

    uploaded_at = Column(DateTime(timezone=True), default=lambda: datetime.datetime.now(datetime.timezone.utc), nullable=False)
    processed_at = Column(DateTime(timezone=True), nullable=True)

    # Relationships
    subject = relationship("Subject", backref="materials")
    teacher = relationship("User", backref="materials_uploaded")

    @property
    def stalled(self) -> bool:
        """Still "processing" long after any run would have ended, so the
        server must have stopped in the middle of it."""
        if self.status != "processing":
            return False
        started = self.processing_started_at or self.uploaded_at
        if started.tzinfo is None:  # SQLite drops the zone
            started = started.replace(tzinfo=datetime.timezone.utc)
        return started < datetime.datetime.now(datetime.timezone.utc) - STALLED_AFTER
