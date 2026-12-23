from decimal import Decimal

from test_gold import CII

from invoice_agent_de.gold import parse_cii
from invoice_agent_de.router import route

GROSS = parse_cii(CII).gross_total
PAGE = f"Rechnung RE-2026-4711   Gesamtbetrag {str(GROSS).replace('.', ',')} EUR"


def test_matching_xml_is_used_without_review():
    r = route(CII, PAGE)
    assert r.source == "xml" and not r.needs_review
    assert r.invoice.net_total == Decimal("250.00")


def test_number_split_by_the_text_layer_still_matches():
    assert not route(CII, PAGE.replace("RE-2026-4711", "RE-2026-4 711")).needs_review


def test_different_total_keeps_the_xml_but_asks_a_human():
    r = route(CII, "Rechnung RE-2026-4711   Gesamtbetrag 111,11 EUR")
    assert r.source == "xml" and r.needs_review
    assert r.conflicts == [f"gross total {GROSS} is not on the page"]


def test_different_number_asks_a_human():
    r = route(CII, PAGE.replace("4711", "4712"))
    assert r.source == "xml" and len(r.conflicts) == 1


def test_scan_without_text_cannot_be_confirmed():
    assert route(CII, "").needs_review


def test_xml_without_lines_goes_to_the_model():
    tag = b"IncludedSupplyChainTradeLineItem"
    r = route(CII.replace(tag, b"SomethingElse"), PAGE)
    assert (r.source, r.invoice, r.reason) == ("llm", None, "XML without invoice lines")


def test_missing_or_broken_xml_goes_to_the_model():
    assert route(None, PAGE).reason == "no embedded XML"
    assert route(b"<broken", PAGE).reason.startswith("unreadable XML")
    assert route(b"<other/>", PAGE).source == "llm"
