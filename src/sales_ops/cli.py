"""Command-line interface for Sales Ops Research."""

import argparse

from sales_ops import __version__


def main() -> None:
    """Entry point for the ``sales`` command."""
    parser = argparse.ArgumentParser(
        prog="sales",
        description="Sales Ops Research - Account research and briefing copilot.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"sales-ops-research {__version__}",
    )
    parser.parse_args()
