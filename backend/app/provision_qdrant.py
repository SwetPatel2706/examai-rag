"""Explicit local/deployment command: provision and validate the one Qdrant collection."""
from app.services.ingestion.embedder import LocalEmbedder
from app.utils.qdrant_client import PAYLOAD_INDEXES, QdrantStore
from app.config import settings

def main() -> None:
    embedder = LocalEmbedder(settings.EMBEDDING_MODEL)
    dimension = embedder.dimension
    store = QdrantStore()
    store.ensure_collection(dimension)
    print(f"Validated Qdrant collection {settings.QDRANT_COLLECTION!r} with dimension {dimension}.")

    store.ensure_payload_indexes()
    for field, schema in PAYLOAD_INDEXES.items():
        print(f"  Ensured {schema.value} index on '{field}'.")

    print("Done — all payload indexes are in place.")

if __name__ == "__main__":
    main()
