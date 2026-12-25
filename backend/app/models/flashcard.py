import uuid
import datetime
from sqlalchemy import Column, String, DateTime, ForeignKey, Integer, JSON
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import backref, relationship
from app.db.session import Base

class FlashcardDeck(Base):
    __tablename__ = "flashcard_decks"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    student_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    subject_id = Column(UUID(as_uuid=True), ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False, index=True)
    source_material_ids = Column(JSON, nullable=True)  # List of material IDs used to generate this deck
    title = Column(String, nullable=False)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.datetime.now(datetime.timezone.utc), nullable=False)

    # Relationships
    student = relationship("User", backref="flashcard_decks")
    subject = relationship("Subject", backref="flashcard_decks")

class Flashcard(Base):
    __tablename__ = "flashcards"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    deck_id = Column(UUID(as_uuid=True), ForeignKey("flashcard_decks.id", ondelete="CASCADE"), nullable=False, index=True)
    # Generated order. Without it, rating a card (an UPDATE) can move it within
    # the deck, because Postgres returns rows in no guaranteed order.
    position = Column(Integer, nullable=False, default=0, server_default="0")
    front = Column(String, nullable=False)
    back = Column(String, nullable=False)
    mastery_state = Column(String, default="new", nullable=False)  # "new", "learning", "mastered"

    # Relationships
    deck = relationship("FlashcardDeck", backref=backref("cards", order_by="(Flashcard.position, Flashcard.id)"))
