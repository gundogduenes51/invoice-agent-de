from datetime import date
from decimal import Decimal

from invoice_agent_de.evaluate import compare, compare_value
from invoice_agent_de.extract import ExtractedInvoice, ExtractedLine, _dec, to_invoice
from invoice_agent_de.schema import Invoice, LineItem


def test_outcomes():
    assert (
        compare_value("gross_total", Decimal("297.50"), Decimal("297.5")) == "correct"
    )
    assert compare_value("gross_total", Decimal("297.50"), Decimal("279.50")) == "wrong"
    assert compare_value("iban", "DE89370400440532013000", None) == "missed"
    assert compare_value("due_date", None, date(2026, 1, 1)) == "hallucinated"
    assert compare_value("due_date", None, None) == "absent"


def test_identifier_ignores_whitespace_and_case():
    assert compare_value("invoice_number", "471102", "4 71102") == "correct"
    assert (
        compare_value("iban", "DE89370400440532013000", "de89 3704 0044 0532 0130 00")
        == "correct"
    )


def test_names_tolerate_punctuation_and_small_typos():
    assert (
        compare_value("seller_name", "Lieferant GmbH", "LIEFERANT GMBH.") == "correct"
    )
    assert compare_value("seller_name", "Lieferant GmbH", "Kunde AG") == "wrong"


def test_lines_match_independent_of_order():
    a = LineItem(name="Toner", net_amount=Decimal(250), quantity=Decimal(4))
    b = LineItem(name="Papier", net_amount=Decimal("12.5"), quantity=Decimal(5))
    res = compare(Invoice(lines=[a, b]), Invoice(lines=[b, a]))
    assert res.matched_lines == 2
    assert res.lines["net_amount"]["correct"] == 2


def test_missing_line_counts_as_missed():
    a = LineItem(name="Toner", net_amount=Decimal(250))
    res = compare(Invoice(lines=[a]), Invoice(lines=[]))
    assert res.matched_lines == 0
    assert res.lines["net_amount"]["missed"] == 1


def test_amount_parsing_tolerates_german_format():
    assert _dec("1.234,50 EUR") == Decimal("1234.50")
    assert _dec("1234.50") == Decimal("1234.50")
    assert _dec("19 %") == Decimal(19)
    assert _dec("n/a") is None


def test_to_invoice_converts_types():
    x = ExtractedInvoice(
        invoice_number="RE-1",
        issue_date="2026-12-03",
        type_code="380",
        currency="EUR",
        due_date="bad",
        seller_name="A",
        seller_vat_id=None,
        buyer_name="B",
        iban="de89 3704 0044 0532 0130 00",
        allowance_total=None,
        charge_total="0.00",
        net_total="250.00",
        vat_total="47.50",
        gross_total="297.50",
        amount_due=None,
        lines=[
            ExtractedLine(
                name="Toner",
                quantity="4",
                unit_code="H87",
                net_unit_price="62.5",
                net_amount="250",
                vat_rate="19",
            )
        ],
    )
    inv = to_invoice(x)
    assert inv.issue_date == date(2026, 12, 3)
    assert inv.due_date is None
    assert inv.iban == "DE89370400440532013000"
    assert inv.lines[0].net_amount == Decimal(250)


def test_compact_keeps_column_gap_but_drops_padding():
    from invoice_agent_de.extract import compact

    assert compact("Menge          Preis      \n") == "Menge   Preis"


def test_strict_mode_turns_off_later_rules():
    # Unit equivalence, type class and name containment exist only in the corrected score.
    assert compare_value("unit_code", "C62", "H87") == "correct"
    assert compare_value("unit_code", "C62", "H87", strict=True) == "wrong"
    assert compare_value("type_code", "575", "380") == "correct"
    assert compare_value("type_code", "575", "380", strict=True) == "wrong"
    assert (
        compare_value("seller_name", "Au bon moulin", "Au bon moulin SARL") == "correct"
    )
    assert (
        compare_value("seller_name", "Au bon moulin", "Au bon moulin SARL", strict=True)
        == "wrong"
    )
    # A gold name that is not on the page is unscored, but counts in strict mode.
    assert (
        compare_value("seller_name", "Alpha GmbH", "Beta GmbH", page="Beta GmbH")
        == "unverifiable"
    )
    assert (
        compare_value(
            "seller_name", "Alpha GmbH", "Beta GmbH", page="Beta GmbH", strict=True
        )
        == "wrong"
    )


def test_amount_conversion_ignores_a_unit_but_never_a_sign():
    from invoice_agent_de.extract import _dec

    assert _dec("2 Stk") == Decimal(2)
    assert _dec("4,5 Std.") == Decimal("4.5")
    assert _dec("1.234,50 EUR") == Decimal("1234.50")
    assert _dec("-7.90") == Decimal("-7.90")
    assert _dec("0,23-") is None
    assert _dec("3 x 2") is None
