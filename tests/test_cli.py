from __future__ import annotations

import pytest

from xianyu_crawler import cli


def test_cli_without_subcommand_starts_gui(monkeypatch) -> None:
    captured = {}

    def fake_run_gui(args) -> None:
        captured["host"] = args.host
        captured["port"] = args.port
        captured["no_browser"] = args.no_browser

    monkeypatch.setattr(cli, "_run_gui", fake_run_gui)
    cli.main([])

    assert captured["host"]
    assert isinstance(captured["port"], int)
    assert captured["no_browser"] is False


def test_cli_gui_options_are_parsed(monkeypatch) -> None:
    captured = {}

    def fake_run_gui(args) -> None:
        captured.update(host=args.host, port=args.port, no_browser=args.no_browser)

    monkeypatch.setattr(cli, "_run_gui", fake_run_gui)
    cli.main(["gui", "--host", "127.0.0.1", "--port", "9001", "--no-browser"])

    assert captured == {"host": "127.0.0.1", "port": 9001, "no_browser": True}


def test_cli_search_failure_sets_exit_code(monkeypatch) -> None:
    monkeypatch.setattr(cli, "_run_search", lambda args: 1)
    with pytest.raises(SystemExit) as error:
        cli.main(["search", "iPhone"])
    assert error.value.code == 1


def test_cli_detail_failure_sets_exit_code(monkeypatch) -> None:
    monkeypatch.setattr(cli, "_run_detail", lambda args: 2)
    with pytest.raises(SystemExit) as error:
        cli.main(["detail", "1234567890123", "--json"])
    assert error.value.code == 2
