"""Split parsed documents into chunks the embedding model can read in full."""
from collections.abc import Callable
from dataclasses import dataclass

# The model ignores everything past its token limit (256 for MiniLM), so text
# beyond it would be stored but never found. Ordinary prose fits about 190
# words; formulas, code and non-English text use more tokens per word, so the
# token budget is enforced as well.
MAX_WORDS = 180
OVERLAP_WORDS = 40
MAX_TOKENS = 254  # 256 minus the model's start and end markers

TokenCounter = Callable[[list[str]], list[int]]


@dataclass
class Chunk:
    text: str
    metadata: dict
    index: int


@dataclass(frozen=True)
class _Word:
    text: str
    tokens: int
    locator: dict


def one_token_per_word(words: list[str]) -> list[int]:
    return [1] * len(words)


def chunk_documents(
    documents: list[dict], *, file_type: str, token_counts: TokenCounter = one_token_per_word
) -> list[Chunk]:
    """Create ordered chunks. Each chunk's ``source_locator`` says where its
    text starts, plus ``end`` when it runs on into a later slide/paragraph."""
    sections = [words for document in documents if (words := _words(document, token_counts))]
    if file_type == "pptx":
        pieces = _slide_pieces(sections)
    elif file_type == "docx":
        # A DOCX "document" is one paragraph, often a single line. Chunking
        # each alone produces fragments with no context, so window over the
        # whole text.
        pieces = [_join(window) for window in _windows([word for section in sections for word in section])]
    else:
        # Windows never cross a PDF page, so the page number is always exact.
        pieces = [_join(window) for section in sections for window in _windows(section)]
    return [Chunk(text, {"source_locator": locator}, i) for i, (text, locator) in enumerate(pieces)]


def _slide_pieces(slides: list[list[_Word]]) -> list[tuple[str, dict]]:
    """Each slide together with the next one, for context. A pair that is too
    long for the model falls back to the first slide alone."""
    pieces = []
    covered = False  # the current slide is already part of the previous pair
    for i, words in enumerate(slides):
        if i + 1 < len(slides):
            pair = words + slides[i + 1]
            if _fits(pair):
                pieces.append(_join(pair))
                covered = True
                continue
        elif covered:
            break
        covered = False
        pieces.extend(_join(window) for window in _windows(words))
    return pieces


def _words(document: dict, token_counts: TokenCounter) -> list[_Word]:
    texts = document["text"].split()
    if not texts:
        return []
    locator = document["metadata"]["source_locator"]
    return [_Word(text, tokens, locator) for text, tokens in zip(texts, token_counts(texts), strict=True)]


def _fits(words: list[_Word]) -> bool:
    return len(words) <= MAX_WORDS and sum(word.tokens for word in words) <= MAX_TOKENS


def _windows(words: list[_Word]) -> list[list[_Word]]:
    """Overlapping windows, each as long as both limits allow."""
    windows = []
    start = 0
    while start < len(words):
        end, tokens = start, 0
        while end < len(words) and end - start < MAX_WORDS and tokens + words[end].tokens <= MAX_TOKENS:
            tokens += words[end].tokens
            end += 1
        end = max(end, start + 1)  # a single oversized word still advances
        windows.append(words[start:end])
        if end == len(words):
            break
        # Token-dense windows hold few words; keep the overlap in proportion.
        start = end - min(OVERLAP_WORDS, (end - start) // 4)
    return windows


def _join(window: list[_Word]) -> tuple[str, dict]:
    return " ".join(word.text for word in window), _span(window[0], window[-1])


def _span(first: _Word, last: _Word) -> dict:
    # Tables are numbered separately from paragraphs, so a range between the
    # two would mean nothing.
    if last.locator["type"] == first.locator["type"] and last.locator["value"] != first.locator["value"]:
        return {**first.locator, "end": last.locator["value"]}
    return dict(first.locator)
