"""Tests for the repair loop. No API calls: a fake extractor plays the model."""

from decimal import Decimal as D

import pytest

from invoice_agent_de.extract import Extraction, Usage
from invoice_agent_de.repair import (
    accept_repair,
    amount_on_page,
    changed_amounts,
    outcome_changes,
    removed_values,
    repair,
    repair_alarms,
)
from invoice_agent_de.schema import Invoice, LineItem

# The real case: a corrected invoice whose discount lost its minus sign.
PAGE = """Rechnungskorrektur RK21012345
Positionssumme -7,90
Gesamtbetrag der Abschläge 0,23
Rechnungssumme ohne USt. -7,67
Steuerbetrag -1,12
Bruttosumme -8,79"""


def inv(allowance="0.23", net="-7.67", line="-7.90", **kw) -> Invoice:
    values = {
        "allowance_total": D(allowance),
        "net_total": D(net) if net else None,
        "vat_total": D("-1.12"),
        "gross_total": D("-8.79"),
        "lines": [LineItem(name="Joghurt", net_amount=D(line))],
    }
    return Invoice(**{**values, **kw})


WRONG = inv()
RIGHT = inv(allowance="-0.23")


# ---- helpers ------------------------------------------------------------------


@pytest.mark.parametrize("amount", ["1234.50", "-1234.50", "0.23", "1000", "99.90"])
def test_amount_on_page(amount):
    page = "Summe 1.234,50 EUR  Rabatt 0,23-  Menge 1.000  Total 99.9"
    assert amount_on_page(D(amount), page) is True


def test_amount_not_on_page():
    assert amount_on_page(D("8.13"), PAGE) is False


def test_changed_amounts_and_removed_values():
    assert changed_amounts(WRONG, WRONG) == []
    assert changed_amounts(WRONG, RIGHT) == [D("-0.23")]
    assert changed_amounts(WRONG, inv(line="-7.67")) == [D("-7.67")]
    assert removed_values(WRONG, RIGHT) == []
    assert removed_values(WRONG, inv(net=None)) == ["net_total"]
    assert removed_values(WRONG, inv(lines=[])) == ["lines"]


def test_printed_bad_iban_is_not_an_alarm():
    bad = inv(allowance="-0.23", iban="DE12123456789012345678")
    assert repair_alarms(bad, PAGE + "\nIBAN DE12 1234 5678 9012 3456 78") == []
    assert len(repair_alarms(bad, PAGE)) == 1
    # The model lost the last digits: the rest is on the page, but not the IBAN.
    cut = inv(allowance="-0.23", iban="DE121234567890123456")
    assert len(repair_alarms(cut, PAGE + "\nIBAN DE12 1234 5678 9012 3456 78")) == 1


# ---- accept_repair (Enes) -----------------------------------------------------


def test_accept_good_repair():
    assert accept_repair(WRONG, RIGHT, PAGE) is True


def test_reject_when_an_alarm_is_left():
    assert accept_repair(WRONG, WRONG, PAGE) is False


def test_reject_invented_amount():
    # All sums fit, but -8.13 and -9.25 are printed nowhere.
    invented = inv(net="-8.13", gross_total=D("-9.25"))
    assert repair_alarms(invented, PAGE) == []
    assert accept_repair(WRONG, invented, PAGE) is False


@pytest.mark.parametrize("new", [inv(net=None), inv(lines=[])])
def test_reject_when_a_removed_value_silences_the_check(new):
    assert repair_alarms(new, PAGE) == []
    assert accept_repair(WRONG, new, PAGE) is False


# ---- the loop -----------------------------------------------------------------


class FakeExtractor:
    """Returns prepared answers one after the other and remembers what it was shown."""

    def __init__(self, *answers: Invoice):
        self.answers = list(answers)
        self.shown: list[list[str]] = []

    def repair(self, text, previous, alarms):
        self.shown.append(alarms)
        return Extraction(self.answers.pop(0), None, Usage("fake", 1, 1, 0.1, 0.001))


def test_loop_does_not_call_the_model_without_alarms():
    fake = FakeExtractor()
    assert repair(fake, PAGE, RIGHT).status == "clean"
    assert fake.shown == []


def test_loop_repairs_in_the_first_round():
    fake = FakeExtractor(RIGHT)
    res = repair(fake, PAGE, WRONG)
    assert (res.status, res.invoice, len(res.usages)) == ("repaired", RIGHT, 1)
    assert "net_total is -7.67" in fake.shown[0][0]


def test_loop_tries_again_after_a_rejected_answer():
    fake = FakeExtractor(inv(net="-8.13", gross_total=D("-9.25")), RIGHT)
    res = repair(fake, PAGE, WRONG)
    assert (res.status, res.invoice, len(res.usages)) == ("repaired", RIGHT, 2)
    assert "rejected" in fake.shown[1][0]


def test_loop_keeps_the_first_answer_after_two_failures():
    fake = FakeExtractor(inv(allowance="5"), inv(allowance="6"), RIGHT)
    res = repair(fake, PAGE, WRONG)
    assert (res.status, res.invoice, len(res.usages)) == ("needs_review", WRONG, 2)


def test_outcome_changes_counts_both_directions():
    assert outcome_changes(RIGHT, WRONG, RIGHT, PAGE) == {"fixed": 1, "broken": 0}
    assert outcome_changes(RIGHT, RIGHT, WRONG, PAGE) == {"fixed": 0, "broken": 1}
