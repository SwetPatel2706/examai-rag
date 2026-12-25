from io import BytesIO

from .docx_parser import table_text


def _position(shape) -> tuple[int, int]:
    # Placeholders that inherit their position report None for top/left.
    return (shape.top or 0, shape.left or 0)


def _shape_texts(shapes) -> list[str]:
    """Text of every shape in reading order, including tables and groups."""
    texts = []
    for shape in sorted(shapes, key=_position):
        if hasattr(shape, "shapes"):  # group shape
            texts.extend(_shape_texts(shape.shapes))
        elif getattr(shape, "has_table", False):
            texts.append(table_text(shape.table))
        elif getattr(shape, "has_text_frame", False):
            texts.append(shape.text_frame.text.strip())
    return [text for text in texts if text]


def parse_pptx(data: bytes) -> list[dict]:
    try:
        from pptx import Presentation
    except ImportError as exc:
        raise RuntimeError("PPTX ingestion requires the python-pptx dependency") from exc
    presentation = Presentation(BytesIO(data))
    documents = []
    for slide_number, slide in enumerate(presentation.slides, start=1):
        texts = _shape_texts(slide.shapes)
        if not texts:
            continue
        title = getattr(slide.shapes.title, "text", "").strip() if slide.shapes.title else ""
        body = "\n".join(texts)
        if title and title not in body:
            body = f"{title}\n{body}"
        documents.append({"text": body, "metadata": {"source_locator": {"type": "slide", "value": slide_number}}})
    return documents
