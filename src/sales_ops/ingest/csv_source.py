"""Loader for CSV exports of support tickets.

Expected columns: ``id,title,requester,description,priority,status``.
Rows that fail validation are skipped and reported; the run continues.
"""

import csv
from pathlib import Path

from pydantic import ValidationError as PydanticValidationError

from sales_ops.ingest.types import SourceResult
from sales_ops.models import Ticket, TicketPriority, TicketStatus

_EXPECTED_COLUMNS = {"id", "title", "requester"}


def load_tickets_csv(path: str | Path) -> SourceResult[Ticket]:
    """Load tickets from a CSV file."""
    result = SourceResult[Ticket](source="csv")
    csv_path = Path(path)

    if not csv_path.is_file():
        result.errors.append(f"file not found: {csv_path}")
        return result

    with csv_path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        missing = _EXPECTED_COLUMNS - set(reader.fieldnames or [])
        if missing:
            result.errors.append(f"missing columns: {sorted(missing)}")
            return result

        for row_num, row in enumerate(reader, start=2):  # header is row 1
            try:
                result.items.append(
                    Ticket(
                        id=row["id"].strip(),
                        title=row["title"].strip(),
                        requester=row["requester"].strip(),
                        description=(row.get("description") or "").strip(),
                        priority=TicketPriority((row.get("priority") or "medium").strip().lower()),
                        status=TicketStatus((row.get("status") or "open").strip().lower()),
                    )
                )
            except (ValueError, PydanticValidationError) as exc:
                result.errors.append(f"row {row_num}: {exc}")

    return result
