from io import BytesIO

def parse_docx(data: bytes) -> list[dict]:
    """Extract paragraphs and tables in reading order."""
    try:
        from docx import Document
        from docx.table import Table
    except ImportError as exc:
        raise RuntimeError("DOCX ingestion requires the python-docx dependency") from exc
    documents = []
    paragraph_number = table_number = 0
    for block in Document(BytesIO(data)).iter_inner_content():
        if isinstance(block, Table):
            table_number += 1
            text = table_text(block)
            locator = {"type": "table", "value": table_number}
        else:
            paragraph_number += 1
            text = block.text.strip()
            locator = {"type": "paragraph", "value": paragraph_number}
        if text:
            documents.append({"text": text, "metadata": {"source_locator": locator}})
    return documents


def table_text(table) -> str:
    """One ``a | b | c`` line per row. Shared with the PPTX parser."""
    lines = []
    for row in table.rows:
        cells = [" ".join(cell.text.split()) for cell in row.cells]
        # python-docx repeats a merged cell once per grid column it spans.
        cells = [cell for i, cell in enumerate(cells) if cell and (i == 0 or cell != cells[i - 1])]
        if cells:
            lines.append(" | ".join(cells))
    return "\n".join(lines)
