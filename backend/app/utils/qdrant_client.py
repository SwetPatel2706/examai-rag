import uuid
from functools import lru_cache
from qdrant_client import QdrantClient, models
from app.config import settings

# Payload indexes required by our filters: Qdrant Cloud rejects filtering on
# unindexed fields. Range filters (chunk_index >= N) need an integer index.
PAYLOAD_INDEXES = {
    "material_id": models.PayloadSchemaType.KEYWORD,
    "subject_id": models.PayloadSchemaType.KEYWORD,
    "teacher_id": models.PayloadSchemaType.KEYWORD,
    "chunk_index": models.PayloadSchemaType.INTEGER,
}


def _is_missing_collection(exc: Exception) -> bool:
    message = str(exc).lower()
    return "doesn't exist" in message or "not found" in message


def point_id(material_id: uuid.UUID, chunk_index: int) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{material_id}:{chunk_index}"))

class QdrantStore:
    def __init__(self, client=None, collection: str | None = None):
        self.client = client or QdrantClient(url=settings.QDRANT_URL, api_key=settings.QDRANT_API_KEY,
                                             timeout=settings.QDRANT_TIMEOUT_SECONDS)
        self.collection = collection or settings.QDRANT_COLLECTION
        self._verified_dimension: int | None = None

    def ensure_collection(self, dimension: int) -> None:
        if self._verified_dimension == dimension:
            return
        try:
            info = self.client.get_collection(self.collection)
            vectors = info.config.params.vectors
            if isinstance(vectors, dict):
                if len(vectors) == 1 and "" in vectors:
                    size = vectors[""].size
                else:
                    raise ValueError(f"Qdrant collection '{self.collection}' uses multiple or named vectors which are incompatible with single unnamed vector operations")
            else:
                size = vectors.size
            if size != dimension:
                raise ValueError(f"Qdrant collection dimension {size} does not match embedding dimension {dimension}")
        except Exception as exc:
            if not _is_missing_collection(exc):
                raise
            self.client.create_collection(self.collection, vectors_config=models.VectorParams(size=dimension, distance=models.Distance.COSINE))
            self.ensure_payload_indexes()
        self._verified_dimension = dimension

    def ensure_payload_indexes(self) -> None:
        """Create the payload indexes (Qdrant ignores ones that exist)."""
        for field, schema in PAYLOAD_INDEXES.items():
            self.client.create_payload_index(
                collection_name=self.collection, field_name=field, field_schema=schema
            )

    def upsert(self, vectors: list[list[float]], payloads: list[dict], ids: list[str]) -> None:
        # Pre-flight: lengths must agree before touching the collection.
        if len(vectors) != len(payloads) or len(vectors) != len(ids):
            raise ValueError(
                f"upsert called with mismatched lengths: "
                f"vectors={len(vectors)}, payloads={len(payloads)}, ids={len(ids)}"
            )
        if not vectors:
            return
        dim = len(vectors[0])
        bad = [i for i, v in enumerate(vectors) if len(v) != dim]
        if bad:
            raise ValueError(
                f"upsert called with inconsistent vector dimensions: "
                f"expected {dim}, got wrong dimension at indices {bad[:5]}"
            )
        self.ensure_collection(dim)
        for start in range(0, len(ids), 100):
            end = start + 100
            self.client.upsert(self.collection, points=[models.PointStruct(id=ids[i], vector=vectors[i], payload=payloads[i]) for i in range(start, min(end, len(ids)))])

    def delete_material_tail(self, material_id: uuid.UUID, chunk_count: int) -> None:
        self.client.delete(self.collection, points_selector=models.FilterSelector(filter=models.Filter(must=[
            models.FieldCondition(key="material_id", match=models.MatchValue(value=str(material_id))),
            models.FieldCondition(key="chunk_index", range=models.Range(gte=chunk_count)),
        ])))

    def delete_material(self, material_id: uuid.UUID) -> None:
        try:
            self.client.delete(self.collection, points_selector=models.FilterSelector(filter=models.Filter(must=[models.FieldCondition(key="material_id", match=models.MatchValue(value=str(material_id)))])))
        except Exception as exc:
            # No collection means no vectors to delete, so the goal is met.
            if not _is_missing_collection(exc):
                raise

    def query(self, vector: list[float], subject_id: uuid.UUID, material_ids: list[uuid.UUID], limit: int = 5):
        """Metadata-filtered query used by Phase 3; authorization must precede this call."""
        if not vector:
            raise ValueError("query called with an empty vector; provide a non-empty embedding")
        if self._verified_dimension != len(vector):
            self.ensure_collection(len(vector))
        return self.client.query_points(
            collection_name=self.collection,
            query=vector,
            query_filter=self._scope_filter(subject_id, material_ids),
            limit=limit,
            with_payload=True,
        ).points

    def query_per_material(self, vector: list[float], subject_id: uuid.UUID, material_ids: list[uuid.UUID], limit: int):
        """Like ``query``, but spreads *limit* across the selected materials.

        A plain similarity search can return every chunk from one document;
        generation is expected to cover everything the user selected. Results
        are interleaved (best chunk of each material first) so a context cap
        trims depth rather than dropping whole materials.
        """
        if not vector:
            raise ValueError("query called with an empty vector; provide a non-empty embedding")
        if self._verified_dimension != len(vector):
            self.ensure_collection(len(vector))
        groups = self.client.query_points_groups(
            collection_name=self.collection,
            group_by="material_id",
            query=vector,
            query_filter=self._scope_filter(subject_id, material_ids),
            limit=len(material_ids),
            group_size=max(1, -(-limit // len(material_ids))),
            with_payload=True,
        ).groups
        depth = max((len(group.hits) for group in groups), default=0)
        interleaved = [group.hits[i] for i in range(depth) for group in groups if i < len(group.hits)]
        return interleaved[:max(limit, len(material_ids))]

    @staticmethod
    def _scope_filter(subject_id: uuid.UUID, material_ids: list[uuid.UUID]) -> models.Filter:
        return models.Filter(must=[
            models.FieldCondition(key="subject_id", match=models.MatchValue(value=str(subject_id))),
            models.FieldCondition(key="material_id", match=models.MatchAny(any=[str(value) for value in material_ids])),
        ])


@lru_cache(maxsize=1)
def get_qdrant_store() -> QdrantStore:
    """Process-wide store: reuses one connection pool and verifies the
    collection once instead of on every request."""
    return QdrantStore()

