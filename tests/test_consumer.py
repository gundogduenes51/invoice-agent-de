"""Invoices to private customers: prices with VAT, several invoices in one PDF.

All names and numbers here are invented.
"""

from decimal import Decimal as D

import pytest

from invoice_agent_de.consumer import (
    check_one_invoice,
    invoice_numbers,
    lines_to_net,
)
from invoice_agent_de.extract import Extraction, Usage
from invoice_agent_de.repair import repair
from invoice_agent_de.schema import Invoice, LineItem
from invoice_agent_de.validate import validate


def line(amount, unit=None, quantity="1", rate="19"):
    return LineItem(
        name="Ware",
        quantity=D(quantity),
        net_unit_price=D(unit or amount),
        net_amount=D(amount),
        vat_rate=None if rate is None else D(rate),
    )


def inv(net, vat, gross, *lines, **kw):
    return Invoice(
        net_total=D(net), vat_total=D(vat), gross_total=D(gross), lines=lines, **kw
    )


def amounts(i):
    return [(x.net_unit_price, x.net_amount) for x in i.lines]


def test_gross_lines_become_net():
    shop = inv("50.00", "9.50", "59.50", line("35.70"), line("23.80", "11.90", "2"))
    fixed = lines_to_net(shop)
    assert amounts(fixed) == [(D("30.00"), D("30.00")), (D("10.00"), D("20.00"))]
    assert validate(shop) and not validate(fixed)
    assert shop.lines[0].net_amount == D("35.70")  # the original is not touched


def test_two_vat_rates():
    shop = inv("200.00", "26.00", "226.00", line("119"), line("107", rate="7"))
    assert [a for _, a in amounts(lines_to_net(shop))] == [D("100.00"), D("100.00")]


def test_unit_price_that_is_already_net_stays():
    shop = inv("20.00", "3.80", "23.80", line("23.80", "10.00", "2"))
    assert amounts(lines_to_net(shop)) == [(D("10.00"), D("20.00"))]


def test_credit_note_with_negative_amounts():
    shop = inv("-100.00", "-19.00", "-119.00", line("-119.00"))
    assert amounts(lines_to_net(shop)) == [(D("-100.00"), D("-100.00"))]


@pytest.mark.parametrize(
    "same",
    [
        inv("100.00", "19.00", "119.00", line("100.00")),  # already net
        inv("100.00", "0.00", "100.00", line("100.00")),  # no VAT
        inv("100.00", "19.00", "119.00", line("110.00")),  # neither net nor gross
        inv("100.00", "19.00", "119.00", line("119.00", rate=None)),  # rate unknown
        inv("100.00", "19.00", "119.00", line("119.00", rate="7")),  # rate is wrong
        inv("119.00", "19.00", "119.00", line("119.00")),  # totals are wrong
        inv("100.00", "19.00", "119.00"),  # no lines
        Invoice(lines=[line("119.00")]),  # no totals
    ],
)
def test_without_proof_nothing_changes(same):
    assert lines_to_net(same) is same


class Model:
    def __init__(self, answer):
        self.answer = answer

    def repair(self, page, previous, alarms):
        return Extraction(self.answer, None, Usage("fake", 1, 1, 0.1, 0.0))


def test_gross_lines_need_no_repair_call():
    shop = inv("100.00", "19.00", "119.00", line("119.00"))
    r = repair(None, "", shop)  # None: calling the model would fail
    assert (r.status, r.gross_lines, r.usages) == ("clean", True, [])


def test_repair_can_correct_the_total_of_an_invoice_with_gross_lines():
    page = "Gesamt 119,00  Netto 100,00  Steuer 19,00"
    first = inv("119.00", "19.00", "119.00", line("119.00"))
    r = repair(Model(inv("100.00", "19.00", "119.00", line("119.00"))), page, first)
    assert (r.status, r.gross_lines) == ("repaired", True)
    assert r.invoice.lines[0].net_amount == D("100.00")


def test_repair_still_rejects_an_invented_total():
    page = "Gesamt 119,00  Steuer 19,00"  # 100,00 is not printed
    first = inv("119.00", "19.00", "119.00", line("119.00"))
    r = repair(Model(inv("100.00", "19.00", "119.00", line("119.00"))), page, first)
    assert r.status == "needs_review" and r.invoice == first


def test_several_invoices_are_found():
    page = "Ticket 1  Rechnung#ab-17/1\nTicket 2  Rechnung#ab-17/2\nRechnung#c-9"
    assert invoice_numbers(page) == ["AB-17/1", "AB-17/2", "C-9"]
    assert "3 invoice numbers" in check_one_invoice(page)


@pytest.mark.parametrize(
    "page",
    [
        "Rechnungsnummer: RE-17\nSeite 2\nRechnungs-Nr. RE-17",  # repeated
        "Rechnungskorrektur Nr. K-1   Ursprungsbeleg-Nr : R-17",
        "Gutschriftsnummer G-1 zu Rechnung Nr. R-17",
        "Rechnungsnummer R-18, Korrektur zur Rechnung Nr. R-17",
        "Rechnungsnummer:   Lieferadresse:",  # a label without a number
        "",
    ],
)
def test_one_invoice(page):
    assert check_one_invoice(page) is None
