import sqlite3
from datetime import date
from decimal import Decimal

import pytest

from invoice_agent_de.history import History, compare_invoices, same_seller
from invoice_agent_de.schema import Invoice

A = "DE89370400440532013000"
B = "DE75512108001245126199"


def inv(number="RE-100", gross="500.00", day=date(2026, 3, 5), iban=A, **kw):
    kw = {"seller_name": "Müller GmbH", "seller_vat_id": "DE123456789"} | kw
    return Invoice(
        invoice_number=number,
        gross_total=Decimal(gross) if gross else None,
        issue_date=day,
        iban=iban,
        lines=[],
        **kw,
    )


# ---- compare_invoices


def test_compare_same_number_and_amount_is_a_duplicate():
    assert compare_invoices(inv(), inv()) == "duplicate"


def test_compare_number_ignores_dash_space_and_case():
    assert compare_invoices(inv("re 100"), inv("RE-100")) == "duplicate"


def test_compare_same_number_other_date_is_still_a_duplicate():
    assert compare_invoices(inv(day=date(2026, 3, 9)), inv()) == "duplicate"


def test_compare_same_number_other_amount_needs_review():
    assert compare_invoices(inv(gross="650.00"), inv()) == "review"


def test_compare_other_number_same_amount_and_date_needs_review():
    assert compare_invoices(inv("RE-101"), inv()) == "review"


def test_compare_monthly_rent_is_fine():
    assert compare_invoices(inv("RE-117", day=date(2026, 4, 5)), inv()) is None


def test_compare_other_number_same_date_other_amount_is_fine():
    assert compare_invoices(inv("RE-101", gross="80.00"), inv()) is None


def test_compare_missing_values_are_not_equal():
    assert compare_invoices(inv("RE-101", day=None), inv(day=None)) is None
    assert compare_invoices(inv("RE-101", gross=None), inv(gross=None)) is None


# ---- seller, IBAN and storage


def test_credit_note_iban_is_not_compared(history):
    history.add(inv(iban=A), "h1", "ok")
    refund = inv("GS-1", gross="50.00", iban=B, type_code="381")
    assert history.check(refund) == []


def test_credit_note_iban_is_not_learned(history):
    history.add(inv(iban=A), "h1", "ok")
    history.add(inv("GS-1", gross="50.00", iban=B, type_code="381"), "h2", "ok")
    found = history.check(inv("RE-101", gross="70.00", iban=B))
    assert [f.kind for f in found] == ["review"]


def test_seller_is_matched_by_vat_id_then_by_name():
    assert same_seller(inv(seller_name="Mueller"), inv())
    assert not same_seller(inv(seller_vat_id="DE999999999"), inv())
    assert same_seller(inv(seller_vat_id=None, seller_name="MÜLLER GMBH"), inv())
    empty = inv(seller_vat_id=None, seller_name=None)
    assert not same_seller(empty, empty)


@pytest.fixture
def history(monkeypatch):
    # Independent of compare_invoices, so these tests only cover the storage.
    monkeypatch.setattr("invoice_agent_de.history.compare_invoices", lambda a, b: None)
    h = History(":memory:")
    yield h
    h.close()


def test_first_invoice_and_known_iban_are_fine(history):
    assert history.check(inv()) == []
    history.add(inv(), "h1", "ok")
    assert history.check(inv("RE-117")) == []


def test_unapproved_iban_warns_again_until_approved(history):
    history.add(inv(), "h1", "ok")
    fake = history.add(inv("RE-117", iban=B), "h2", "review")
    assert [f.kind for f in history.check(inv("RE-118", iban=B))] == ["review"]
    assert history.approve(fake)
    assert history.check(inv("RE-118", iban=B)) == []
    assert history.check(inv("RE-119", iban=A)) == []


def test_other_sellers_do_not_matter(history):
    history.add(inv(), "h1", "ok")
    assert history.check(inv(iban=B, seller_vat_id="DE999999999")) == []


def test_same_file_is_found_without_extraction(history):
    first = history.add(inv(), "h1", "ok")
    assert history.find_file("h1") == first
    assert history.find_file("h2") is None


def test_unknown_id(history):
    assert not history.approve(7)
    assert not history.reject(7)


def test_reject_takes_back_a_wrong_approval(history):
    history.add(inv(), "h1", "ok")
    fake = history.add(inv("RE-117", iban=B), "h2", "review")
    history.approve(fake)
    assert history.check(inv("RE-118", iban=B)) == []
    history.reject(fake)
    assert [f.kind for f in history.check(inv("RE-118", iban=B))] == ["review"]


def test_file_of_an_earlier_version_still_opens(tmp_path):
    db = sqlite3.connect(tmp_path / "old.db")
    db.execute(
        "CREATE TABLE invoices "
        "(id INTEGER PRIMARY KEY, file_hash TEXT, status TEXT, invoice TEXT)"
    )
    db.execute(
        "INSERT INTO invoices VALUES (1, 'h1', 'ok', ?)", (inv().model_dump_json(),)
    )
    db.commit()
    db.close()
    h = History(tmp_path / "old.db")
    h.add(inv("RE-2"), "h2", "review", ["why"])
    assert h.rows()[0] == (1, "ok", inv())
    assert h.reasons() == {1: [], 2: ["why"]}
    h.close()


def test_history_survives_a_restart(tmp_path):
    h = History(tmp_path / "new" / "h.db")
    h.add(inv(), "h1", "ok")
    h.close()
    h = History(tmp_path / "new" / "h.db")
    assert h.rows() == [(1, "ok", inv())]
    h.close()


def test_history_reports_the_duplicate(tmp_path):
    h = History(":memory:")
    h.add(inv(), "h1", "ok")
    assert [f.kind for f in h.check(inv())] == ["duplicate"]
    h.close()
