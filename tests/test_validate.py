"""Tests for the validators."""

from decimal import Decimal as D

import pytest
from stdnum import iban as stdnum_iban

from invoice_agent_de.schema import Invoice, LineItem
from invoice_agent_de.validate import (
    check_lines_sum,
    check_totals,
    iban_valid,
    validate,
    vat_id_valid,
)


def inv(**kw) -> Invoice:
    return Invoice(**kw)


# ---- check_totals -----------------------------------------------------------


def test_totals_ok():
    assert (
        check_totals(
            inv(net_total=D("473.00"), vat_total=D("56.87"), gross_total=D("529.87"))
        )
        is None
    )


def test_totals_wrong_gross():
    msg = check_totals(
        inv(net_total=D("100.00"), vat_total=D("19.00"), gross_total=D("191.00"))
    )
    assert msg is not None and "gross_total" in msg


def test_totals_one_cent_rounding_is_ok():
    assert (
        check_totals(
            inv(net_total=D("10.00"), vat_total=D("1.90"), gross_total=D("11.91"))
        )
        is None
    )


def test_totals_two_cents_is_not_ok():
    assert (
        check_totals(
            inv(net_total=D("10.00"), vat_total=D("1.90"), gross_total=D("11.92"))
        )
        is not None
    )


def test_totals_credit_note_negative():
    assert (
        check_totals(
            inv(net_total=D("-7.67"), vat_total=D("-1.46"), gross_total=D("-9.13"))
        )
        is None
    )
    # The model dropped the minus sign on the VAT only: must fail.
    assert (
        check_totals(
            inv(net_total=D("-7.67"), vat_total=D("1.46"), gross_total=D("-9.13"))
        )
        is not None
    )


def test_totals_missing_value_is_skipped():
    assert check_totals(inv(net_total=D("100.00"), gross_total=D("119.00"))) is None


# ---- check_lines_sum --------------------------------------------------------


def line(amount: str) -> LineItem:
    return LineItem(net_amount=D(amount))


def test_lines_sum_ok():
    assert (
        check_lines_sum(
            inv(net_total=D("473.00"), lines=[line("198.00"), line("275.00")])
        )
        is None
    )


def test_lines_sum_with_discount_and_charge():
    # Real sample invoice EN16931_Rabatte.pdf: 202.70 - 14.73 + 5.80 = 193.77
    lines = [line("10.00"), line("27.50"), line("109.80"), line("55.40")]
    totals = {"net_total": D("193.77"), "charge_total": D("5.80"), "lines": lines}
    assert check_lines_sum(inv(allowance_total=D("14.73"), **totals)) is None
    assert check_lines_sum(inv(**totals)) is not None  # the discount was missed


def test_lines_sum_wrong():
    msg = check_lines_sum(
        inv(net_total=D("437.00"), lines=[line("198.00"), line("275.00")])
    )
    assert msg is not None and "net_total" in msg


def test_lines_sum_skipped_without_lines_or_amounts():
    assert check_lines_sum(inv(net_total=D("473.00"))) is None
    assert (
        check_lines_sum(
            inv(net_total=D("473.00"), lines=[line("198.00"), LineItem(name="x")])
        )
        is None
    )
    assert check_lines_sum(inv(lines=[line("198.00")])) is None


# ---- iban_valid -------------------------------------------------------------


@pytest.mark.parametrize(
    "iban",
    [
        "DE89370400440532013000",
        "DE89 3704 0044 0532 0130 00",
        "de89370400440532013000",
        "GB82WEST12345698765432",
        "FR1420041010050500013M02606",
    ],
)
def test_iban_valid(iban):
    assert iban_valid(iban) is True


@pytest.mark.parametrize(
    "iban",
    [
        "DE89370400440532013001",  # last digit changed
        "DE12123456789012345678",  # fake sample IBAN from the corpus
        "DE89",  # too short
        "DE89-3704-0044-0532-0130-00",  # symbols
        "",
    ],
)
def test_iban_invalid(iban):
    assert iban_valid(iban) is False


def test_iban_agrees_with_stdnum_on_gold_like_values():
    samples = [
        "DE89370400440532013000",
        "DE12123456789012345678",
        "DE75123456780000001234",
        "FR7612542547256985425874698",
        "GB82WEST12345698765432",
        "DE02120300000000202051",
    ]
    for s in samples:
        assert iban_valid(s) == stdnum_iban.is_valid(s), s


# ---- vat_id_valid -----------------------------------------------------------


@pytest.mark.parametrize(
    "vat_id",
    [
        "DE123456789",
        "de 123 456 789",
        "FR32123456789",
        "FR 32 123 456 789",
        "GB999999999",
        "ATU12345678",
    ],
)
def test_vat_id_valid(vat_id):
    assert vat_id_valid(vat_id) is True


@pytest.mark.parametrize(
    "vat_id",
    [
        "DE12345678",
        "DE1234567890",
        "123456789",
        "DE12345678A",
        "GB12345678",
        "201/113/40209",
        "",
    ],
)
def test_vat_id_invalid(vat_id):
    assert vat_id_valid(vat_id) is False


# ---- validate (all together) ------------------------------------------------


def test_validate_clean_invoice_has_no_messages():
    good = inv(
        net_total=D("473.00"),
        vat_total=D("56.87"),
        gross_total=D("529.87"),
        iban="DE89370400440532013000",
        seller_vat_id="DE123456789",
        lines=[line("198.00"), line("275.00")],
    )
    assert validate(good) == []


def test_validate_collects_every_failure():
    bad = inv(
        net_total=D("473.00"),
        vat_total=D("56.87"),
        gross_total=D("592.87"),
        iban="DE89370400440532013001",
        seller_vat_id="201/113/40209",
        lines=[line("198.00"), line("257.00")],
    )
    assert len(validate(bad)) == 4
