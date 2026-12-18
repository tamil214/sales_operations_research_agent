"""Loader for Markdown knowledge documents.

Each ``*.md`` file becomes a :class:`Document`. Optional YAML-style front
matter supplies ``id`` and ``title``; when absent they are derived from the
filename and the first heading. Files with a malformed front-matter block
are skipped and reported.
"""

from pathlib import Path

from pydantic import ValidationError as PydanticValidationError

from sales_ops.ingest.types import SourceResult
from sales_ops.models import Document

_FRONT_MATTER_DELIMITER = "---"


def _parse_front_matter(text: str) -> tuple[dict[str, str], str]:
    """Split ``text`` into (front_matter dict, body).

    Raises:
        ValueError: If the front-matter block is unterminated or a line is
            not a ``key: value`` pair.
    """
    if not text.startswith(_FRONT_MATTER_DELIMITER):
        return {}, text

    lines = text.splitlines()
    end = next(
        (i for i in range(1, len(lines)) if lines[i].strip() == _FRONT_MATTER_DELIMITER),
        None,
    )
    if end is None:
        msg = "unterminated front matter"
        raise ValueError(msg)

    meta: dict[str, str] = {}
    for line in lines[1:end]:
        if not line.strip():
            continue
        if ":" not in line:
            msg = f"invalid front-matter line: {line!r}"
            raise ValueError(msg)
        key, _, value = line.partition(":")
        meta[key.strip()] = value.strip()

    body = "\n".join(lines[end + 1 :]).strip()
    return meta, body


def _title_from_body(body: str, fallback: str) -> str:
    for line in body.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return fallback


def load_markdown_dir(directory: str | Path) -> SourceResult[Document]:
    """Load every ``*.md`` file under ``directory`` into Documents."""
    result = SourceResult[Document](source="markdown")
    root = Path(directory)

    if not root.is_dir():
        result.errors.append(f"directory not found: {root}")
        return result

    for path in sorted(root.rglob("*.md")):
        try:
            text = path.read_text(encoding="utf-8")
            meta, body = _parse_front_matter(text)
            doc_id = meta.get("id") or path.stem
            title = meta.get("title") or _title_from_body(body, path.stem)
            content = body or text
            result.items.append(
                Document(
                    id=doc_id,
                    title=title,
                    source_uri=path.as_uri(),
                    content=content,
                )
            )
        except (OSError, ValueError, PydanticValidationError) as exc:
            result.errors.append(f"{path.name}: {exc}")

    return result
