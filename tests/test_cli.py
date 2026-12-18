"""Tests for the sales command-line interface."""

import pytest

from sales_ops import __version__
from sales_ops.cli import main


def test_no_args_runs_cleanly(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.argv", ["sales"])
    main()


def test_version_output(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sys.argv", ["sales", "--version"])
    with pytest.raises(SystemExit) as exc_info:
        main()
    assert exc_info.value.code == 0
    out = capsys.readouterr().out
    assert f"sales-ops-research {__version__}" in out
