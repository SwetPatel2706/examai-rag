import asyncio
import logging
from datetime import datetime, timezone
from uuid import UUID, uuid4
from fastapi import HTTPException
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session
from app.models.material import STALLED_AFTER, Material
from app.models.user import User
from app.services.material_service import get_material_by_id
from app.services.subject_service import check_subject_access
from app.services.ingestion.pipeline import IngestionPipeline, UnreadableMaterialError
from app.utils.qdrant_client import get_qdrant_store
from app.utils.storage import StorageClient, is_missing_object_error, safe_storage_path

logger = logging.getLogger(__name__)

ALLOWED_TYPES = {
    "pdf": "application/pdf",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
MAX_BYTES = 25 * 1024 * 1024
MAX_BYTES_MESSAGE = "Material exceeds the 25 MiB size limit"

# (material id, storage path) pairs captured before their rows are deleted.
MaterialAsset = tuple[UUID, str]


async def upload_material(db: Session, user: User, subject_id: UUID, filename: str, data: bytes, *, storage=None, pipeline=None) -> Material:
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    # Blocking database work runs in the threadpool, never on the event loop.
    material_id, storage_path, version = await run_in_threadpool(
        _create_material, db, user, subject_id, filename, extension, len(data)
    )
    try:
        await (storage or StorageClient()).upload(storage_path, data, ALLOWED_TYPES[extension])
    except Exception as exc:
        logger.exception("Storing the source file failed", extra={"material_id": str(material_id)})
        await run_in_threadpool(_mark_failed, db, material_id, version)
        raise HTTPException(
            status_code=502, detail="The file could not be stored. Please try uploading it again."
        ) from exc
    # From here on the source object is kept even if ingestion fails:
    # retrying a failed material re-reads it from storage.
    return await _ingest(db, material_id, data, version, pipeline)


async def retry_material(db: Session, user: User, material_id: UUID, *, storage=None, pipeline=None) -> Material:
    """Re-run ingestion of a failed or stalled material from its stored file."""
    storage_path, version = await run_in_threadpool(_begin_retry, db, user, material_id)
    try:
        data = await (storage or StorageClient()).download(storage_path)
    except Exception as exc:
        # Without this the row would stay in "processing" with no worker.
        logger.exception("Reading the source file failed", extra={"material_id": str(material_id)})
        await run_in_threadpool(_mark_failed, db, material_id, version)
        if is_missing_object_error(exc):
            raise HTTPException(
                status_code=409,
                detail="The original file is no longer stored. Delete this material and upload it again.",
            ) from exc
        raise HTTPException(
            status_code=502, detail="The original file could not be read. Please try again."
        ) from exc
    return await _ingest(db, material_id, data, version, pipeline)


async def cleanup_material_assets(assets: list[MaterialAsset], *, storage=None, qdrant=None) -> None:
    """Best-effort removal of stored files and vectors for materials whose rows
    are already gone (subject/teacher deletion). Failures are logged only."""
    if not assets:
        return
    storage_client = storage or StorageClient()
    store = qdrant or get_qdrant_store()
    for material_id, storage_path in assets:
        try:
            await storage_client.delete(storage_path)
        except Exception as exc:
            logger.warning("Orphaned storage object %s: %s %s", storage_path, type(exc).__name__, exc)
        try:
            await asyncio.to_thread(store.delete_material, material_id)
        except Exception as exc:
            logger.warning("Orphaned vectors of material %s: %s %s", material_id, type(exc).__name__, exc)


async def _ingest(db: Session, material_id: UUID, data: bytes, version: int, pipeline=None) -> Material:
    try:
        # Parse/chunk/embed + Qdrant upsert are CPU/network-bound and
        # thread-safe by design (striped per-material locks + version guards);
        # run them off the event loop so the server keeps serving requests.
        pipeline_instance = pipeline or IngestionPipeline()
        return await asyncio.to_thread(pipeline_instance.process, db, material_id, data, version=version)
    except Exception as exc:
        await run_in_threadpool(_mark_failed, db, material_id, version)
        if isinstance(exc, UnreadableMaterialError):
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        raise HTTPException(
            status_code=502, detail="The file was uploaded but could not be processed. Use Retry to try again."
        ) from exc


def _create_material(db: Session, user: User, subject_id: UUID, filename: str, extension: str, size: int) -> tuple[UUID, str, int]:
    if user.role != "teacher":
        raise HTTPException(status_code=403, detail="Only teachers can upload materials")
    check_subject_access(db, subject_id, user)
    if extension not in ALLOWED_TYPES:
        raise HTTPException(status_code=415, detail="Unsupported file type. Use PDF, PPTX, or DOCX.")
    if size > MAX_BYTES:
        raise HTTPException(status_code=413, detail=MAX_BYTES_MESSAGE)
    if size == 0:
        raise HTTPException(status_code=422, detail="The file is empty")
    material_id = uuid4()
    material = Material(id=material_id, subject_id=subject_id, teacher_id=user.id, filename=filename,
                        file_type=extension, storage_path=safe_storage_path(material_id, filename),
                        status="processing", ingestion_version=1,
                        processing_started_at=datetime.now(timezone.utc))
    db.add(material)
    db.commit()
    return material.id, material.storage_path, material.ingestion_version


def _begin_retry(db: Session, user: User, material_id: UUID) -> tuple[str, int]:
    material = get_material_by_id(db, material_id, user)
    version = start_retry(db, material, user)
    return material.storage_path, version


def _mark_failed(db: Session, material_id: UUID, version: int) -> None:
    """Flag this ingestion attempt as failed unless a newer one (or a delete)
    has taken over."""
    db.rollback()
    db.query(Material).filter(
        Material.id == material_id,
        Material.ingestion_version == version,
        Material.status != "deleting",
    ).update({"status": "failed"}, synchronize_session=False)
    db.commit()


def start_retry(db: Session, material: Material, user: User) -> int:
    if user.role != "teacher" or material.teacher_id != user.id:
        raise HTTPException(status_code=403, detail="Only the owning teacher can retry ingestion")
    version = material.ingestion_version + 1
    now = datetime.now(timezone.utc)
    # A run cut off by a restart never reaches "failed". If it is in fact
    # still going, the new version makes its result stale.
    stalled = and_(
        Material.status == "processing",
        func.coalesce(Material.processing_started_at, Material.uploaded_at) < now - STALLED_AFTER,
    )
    # Compare-and-set: of two simultaneous retries only one may proceed.
    claimed = (
        db.query(Material)
        .filter(
            Material.id == material.id,
            or_(Material.status == "failed", stalled),
            Material.ingestion_version == material.ingestion_version,
        )
        .update(
            {"ingestion_version": version, "status": "processing", "processed_at": None,
             "processing_started_at": now},
            synchronize_session=False,
        )
    )
    db.commit()
    if not claimed:
        raise HTTPException(status_code=409, detail="This material is still being processed or is already done")
    return version

def mark_deleting(db: Session, material: Material, user: User) -> int:
    if user.role != "teacher" or material.teacher_id != user.id:
        raise HTTPException(status_code=403, detail="Only the owning teacher can delete this material")
    material.ingestion_version += 1
    material.status = "deleting"
    db.commit()
    return material.ingestion_version


async def delete_material(db: Session, user: User, material_id: UUID, *, storage=None, qdrant=None) -> None:
    """Delete the stored file and vectors, then the row. On a partial failure
    the row stays in ``deleting`` so the owner can simply delete again."""
    storage_path = await run_in_threadpool(_begin_delete, db, user, material_id)
    try:
        await (storage or StorageClient()).delete(storage_path)
        await asyncio.to_thread((qdrant or get_qdrant_store()).delete_material, material_id)
    except Exception as exc:
        logger.exception("Material cleanup incomplete", extra={"material_id": str(material_id)})
        raise HTTPException(
            status_code=502, detail="The material could not be fully removed. Please delete it again."
        ) from exc
    await run_in_threadpool(_delete_row, db, material_id)


def _begin_delete(db: Session, user: User, material_id: UUID) -> str:
    material = get_material_by_id(db, material_id, user)
    mark_deleting(db, material, user)
    return material.storage_path


def _delete_row(db: Session, material_id: UUID) -> None:
    db.query(Material).filter(Material.id == material_id).delete(synchronize_session=False)
    db.commit()
