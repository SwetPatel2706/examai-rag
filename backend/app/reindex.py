"""Rebuild the search index of materials from their stored source files.

    ./venv/bin/python -m app.reindex                 # every ready material
    ./venv/bin/python -m app.reindex --material ID   # just one

Run it after changing the chunker or the embedding model. Materials stay
available throughout, one that fails keeps its status, and it is safe to run
again. Demo materials from the seeder have no stored file; re-create those with
``python -m app.seed --with-rag``.
"""
import argparse
import asyncio
import sys
from uuid import UUID

from app.db.session import SessionLocal
from app.models.material import Material
from app.services.ingestion.pipeline import IngestionPipeline
from app.utils.storage import StorageClient, close_shared_client, is_missing_object_error


async def reindex(session_factory=SessionLocal, *, material_id: UUID | None = None, storage=None, pipeline=None) -> dict:
    """Returns the outcome counts: ``done``, ``no_file`` and ``failed``."""
    storage = storage or StorageClient()
    pipeline = pipeline or IngestionPipeline()
    counts = {"done": 0, "no_file": 0, "failed": 0}
    with session_factory() as db:
        query = db.query(Material.id, Material.filename, Material.storage_path, Material.ingestion_version)
        query = query.filter(Material.status == "ready").order_by(Material.uploaded_at)
        if material_id is not None:
            query = query.filter(Material.id == material_id)
        materials = query.all()
        db.commit()
        for i, (mid, filename, path, version) in enumerate(materials, 1):
            try:
                data = await storage.download(path)
                pipeline.process(db, mid, data, version=version, mark_failed=False)
                outcome, note = "done", "re-indexed"
            except Exception as exc:
                missing = is_missing_object_error(exc)
                outcome = "no_file" if missing else "failed"
                note = "skipped, no stored file" if missing else f"FAILED ({type(exc).__name__}: {exc})"
            counts[outcome] += 1
            print(f"[{i}/{len(materials)}] {filename} ({mid}): {note}")
    return counts


async def _run(material_id: UUID | None) -> int:
    try:
        counts = await reindex(material_id=material_id)
    finally:
        await close_shared_client()
    print(f"Re-indexed {counts['done']}, without a stored file {counts['no_file']}, failed {counts['failed']}.")
    return 1 if counts["failed"] else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Rebuild the search index of ready materials.")
    parser.add_argument("--material", type=UUID, help="Only this material id")
    sys.exit(asyncio.run(_run(parser.parse_args().material)))
