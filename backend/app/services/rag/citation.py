import re

from app.schemas.chat import Citation
from app.services.rag.retriever import RetrievedChunk


# "[1]" or "[1][2]", but not code: an index "arr[1]", or a list as in "= [1]".
_CODE = re.compile(r"```.*?(?:```|\Z)|`[^`\n]*`", re.DOTALL)
_INLINE_MARKERS = re.compile(r"(?<![\w\]])(?<![=,+*]\s)(?<![=,+*(])(?<!return\s)(?:\[\d+\])+(?!\s*[*+])")


def inline_markers(answer_text: str) -> list[int]:
    """Source numbers the answer cites in its text."""
    return [int(n) for run in _INLINE_MARKERS.findall(_CODE.sub(" ", answer_text)) for n in re.findall(r"\d+", run)]


def resolve_citations(markers: list[int], chunks: list[RetrievedChunk]) -> list[Citation]:
    by_number = {chunk.number: chunk for chunk in chunks}
    citations = []
    for marker in dict.fromkeys(markers):
        chunk = by_number.get(marker)
        if not chunk:
            continue
        payload = chunk.payload
        try:
            citations.append(Citation(
                marker=marker,
                teacher_name=str(payload["teacher_name"]),
                material_filename=str(payload["filename"]),
                material_id=payload["material_id"],
                source_locator=payload["source_locator"],
            ))
        except (KeyError, TypeError, ValueError):
            # A malformed payload must never become an uncited attribution.
            continue
    return citations

