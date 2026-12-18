"""Export the FastAPI OpenAPI schema to ``web/openapi.json``.

Run from the repo root: ``uv run python scripts/export_openapi.py``.
The web client then generates typed API bindings from this file.
"""

import json
from pathlib import Path

from sales_ops.api import app

OUTPUT = Path(__file__).resolve().parent.parent / "web" / "openapi.json"


def main() -> None:
    OUTPUT.write_text(json.dumps(app.openapi(), indent=2) + "\n", encoding="utf-8")
    print(f"wrote {OUTPUT}")


if __name__ == "__main__":
    main()
