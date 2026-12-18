"""Document chunking for retrieval.

Chunks are split on paragraph boundaries, then on sentences when a paragraph
is too long, with a small character overlap so context isn't lost at seams.
Each chunk carries its source document metadata so answers can cite it.
"""

import re
from dataclasses import dataclass

from sales_ops.models import Corpus, Document

_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")


@dataclass(frozen=True)
class Chunk:
    """A retrievable passage from a document."""

    id: str
    document_id: str
    document_title: str
    source_uri: str
    text: str
    index: int


def _split_long(text: str, max_chars: int) -> list[str]:
    """Split text into pieces of at most ``max_chars`` on sentence boundaries."""
    if len(text) <= max_chars:
        return [text]
    pieces: list[str] = []
    current = ""
    for sentence in _SENTENCE_RE.split(text):
        if current and len(current) + len(sentence) + 1 > max_chars:
            pieces.append(current.strip())
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    if current.strip():
        pieces.append(current.strip())
    # Hard-split any piece still over the limit (no sentence boundaries).
    result: list[str] = []
    for piece in pieces:
        while len(piece) > max_chars:
            result.append(piece[:max_chars].strip())
            piece = piece[max_chars:].strip()
        if piece:
            result.append(piece)
    return result


def chunk_document(
    doc: Document,
    *,
    max_chars: int = 1000,
    overlap: int = 150,
) -> list[Chunk]:
    """Split a document into overlapping chunks."""
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", doc.content) if p.strip()]
    units: list[str] = []
    for paragraph in paragraphs:
        units.extend(_split_long(paragraph, max_chars))

    chunks: list[Chunk] = []
    current = ""
    index = 0
    for unit in units:
        candidate = f"{current}\n\n{unit}".strip() if current else unit
        if len(candidate) > max_chars and current:
            chunks.append(
                Chunk(
                    id=f"{doc.id}#c{index}",
                    document_id=doc.id,
                    document_title=doc.title,
                    source_uri=doc.source_uri,
                    text=current,
                    index=index,
                )
            )
            index += 1
            # Carry an overlap tail into the next chunk.
            current = (current[-overlap:] + "\n\n" + unit).strip() if overlap else unit
        else:
            current = candidate
    if current.strip():
        chunks.append(
            Chunk(
                id=f"{doc.id}#c{index}",
                document_id=doc.id,
                document_title=doc.title,
                source_uri=doc.source_uri,
                text=current,
                index=index,
            )
        )
    return chunks


def chunk_corpus(corpus: Corpus, **kwargs: int) -> list[Chunk]:
    """Chunk every document in the corpus."""
    return [chunk for doc in corpus.documents for chunk in chunk_document(doc, **kwargs)]
