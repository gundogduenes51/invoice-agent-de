"""Approving needs a human in a terminal who types the invoice number."""

import pytest
from typer.testing import CliRunner

from invoice_agent_de import cli, history
from invoice_agent_de.history import History
from invoice_agent_de.schema import Invoice


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "h.db"
    monkeypatch.setattr(history, "History", lambda: History(path))
    monkeypatch.setattr(cli, "_is_terminal", lambda: True)
    h = History(path)
    h.add(Invoice(invoice_number="RE-1", lines=[]), "h1", "review", ["new IBAN"])
    h.add(Invoice(lines=[]), "h2", "review")
    yield h
    h.close()


def call(*args, typed=""):
    return CliRunner().invoke(cli.app, list(args), input=typed)


def status(db, i=1):
    return {n: s for n, s, _ in db.rows()}[i]


def test_right_number_approves_and_shows_the_reason(db):
    r = call("approve", "1", typed="RE-1\n")
    assert r.exit_code == 0 and "new IBAN" in r.output
    assert status(db) == "ok"


@pytest.mark.parametrize("typed", ["RE-2\n", "yes\n", "1\n", ""])
def test_anything_else_changes_nothing(db, typed):
    assert call("approve", "1", typed=typed).exit_code != 0
    assert status(db) == "review"


def test_command_in_the_background_is_refused(db, monkeypatch):
    monkeypatch.setattr(cli, "_is_terminal", lambda: False)
    assert call("approve", "1", typed="RE-1\n").exit_code == 1
    assert status(db) == "review"


def test_invoice_without_number_asks_for_the_id(db):
    assert call("approve", "2", typed="2\n").exit_code == 0
    assert status(db, 2) == "ok"


def test_reject_and_unknown_ids(db):
    assert call("reject", "1").exit_code == 0
    assert status(db) == "rejected"
    assert call("reject", "9").exit_code == 1
    assert call("approve", "9", typed="9\n").exit_code == 1
