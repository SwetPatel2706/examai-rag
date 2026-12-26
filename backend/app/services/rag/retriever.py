from dataclasses import dataclass
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session, joinedload

from app.config import settings
from app.models.material import Material
from app.models.user import User
from app.services.ingestion.embedder import LocalEmbedder
from app.services.subject_service import check_subject_access
from app.utils.qdrant_client import get_qdrant_store


@dataclass(frozen=True)
class RetrievedChunk:
    number: int
    payload: dict


def authorize_materials(db: Session, user: User, subject_id: UUID, material_ids: list[UUID]) -> dict[UUID, dict]:
    """403 unless every material is ready and in the subject. Returns each
    material's current attribution, keyed by id in the order requested.

    Ends the transaction: Qdrant and Gemini calls follow, and holding one of
    the few pooled connections through them would block other requests."""
    check_subject_access(db, subject_id, user)
    requested = list(dict.fromkeys(material_ids))
    ready = {
        material.id: {"teacher_name": material.teacher.name or material.teacher.email, "filename": material.filename}
        for material in db.query(Material)
        .options(joinedload(Material.teacher))
        .filter(Material.id.in_(requested), Material.subject_id == subject_id, Material.status == "ready")
        .all()
    }
    db.commit()
    if set(requested) != set(ready):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="One or more selected materials are not authorized, ready, or in this subject.",
        )
    return {material_id: ready[material_id] for material_id in requested}


class MaterialRetriever:
    def __init__(self, qdrant=None, embedder=None):
        self.qdrant = qdrant or get_qdrant_store()
        self.embedder = embedder or LocalEmbedder(settings.EMBEDDING_MODEL)

    def retrieve_for(self, question: str, db: Session, user: User, subject_id: UUID, material_ids: list[UUID]) -> list[RetrievedChunk]:
        sources = authorize_materials(db, user, subject_id, material_ids)
        query_vector = self.embedder.embed([question])[0]
        points = self.qdrant.query(query_vector, subject_id, list(sources), limit=settings.RAG_TOP_K)
        return _number(points, sources)

    def retrieve_for_generation(self, topic: str, db: Session, user: User, subject_id: UUID, material_ids: list[UUID]) -> list[RetrievedChunk]:
        """Retrieval for quiz/flashcard generation: more chunks than a chat
        answer needs, spread over every selected material."""
        sources = authorize_materials(db, user, subject_id, material_ids)
        query_vector = self.embedder.embed([topic])[0]
        points = self.qdrant.query_per_material(
            query_vector, subject_id, list(sources), limit=settings.RAG_GENERATION_TOP_K
        )
        return _number(points, sources)


def _number(points, sources: dict[UUID, dict]) -> list[RetrievedChunk]:
    """Number the hits for the prompt. The names stored with a vector date from
    ingestion, so the current ones replace them: a citation must name the
    teacher a student can actually ask."""
    current = {str(material_id): source for material_id, source in sources.items()}
    return [
        RetrievedChunk(i, {**(point.payload or {}), **current.get((point.payload or {}).get("material_id"), {})})
        for i, point in enumerate(points, 1)
    ]


def build_context(chunks: list[RetrievedChunk], max_chars: int | None = None) -> str:
    parts: list[str] = []
    used = 0
    max_chars = max_chars or settings.RAG_MAX_CONTEXT_CHARS
    for chunk in chunks:
        text = str(chunk.payload.get("chunk_text", "")).strip()
        if not text:
            continue
        item = f"[{chunk.number}] {text}"
        separator_len = 2 if parts else 0
        remaining = max_chars - used - separator_len
        if remaining <= 0:
            break
        parts.append(item[:remaining])
        used += separator_len + min(len(item), remaining)
    return "\n\n".join(parts)
