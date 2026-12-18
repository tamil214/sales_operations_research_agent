"""Shared result type for source loaders."""

from dataclasses import dataclass, field


@dataclass
class SourceResult[T]:
    """Outcome of loading one source.

    Malformed records are skipped and recorded in ``errors`` rather than
    aborting the whole run.
    """

    source: str
    items: list[T] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def skipped(self) -> int:
        return len(self.errors)
