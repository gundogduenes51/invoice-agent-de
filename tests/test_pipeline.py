"""The whole flow without PDFs and without a model: both are replaced by fakes."""

from datetime import date
from decimal import Decimal as D

import pytest

from invoice_agent_de import pipeline
from invoice_agent_de.extract import Extraction, Usage
from invoice_agent_de.history import History
from invoice_agent_de.router import Route
from invoice_agent_de.schema import Invoice, LineItem

IBAN = "DE89370400440532013000"
PAGE = f"Rechnung RE-1 vom 05.03.2026  Netto 100,00  USt 19,00  Brutto 119,00 {IBAN}"


def inv(**kw) -> Invoice:
    values = {
        "invoice_number": "RE-1",
        "issue_date": date(2026, 3, 5),
        "seller_name": "Müller GmbH",
        "seller_vat_id": "DE123456789",
        "iban": IBAN,
        "net_total": D("100.00"),
        "vat_total": D("19.00"),
        "gross_total": D("119.00"),
        "lines": [LineItem(name="Toner", net_amount=D("100.00"))],
    }
    return Invoice(**{**values, **kw})


class FakeModel:
    name = "fake"

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = 0

    def extract(self, page):
        self.calls += 1
        answer = self.answers.pop(0)
        usage = Usage("fake", 1, 1, 0.1, 0.01)
        if isinstance(answer, str):
            return Extraction(Invoice(), None, usage, error=answer)
        return Extraction(answer, None, usage)

    def repair(self, page, previous, alarms):
        return self.extract(page)


@pytest.fixture
def go(tmp_path, monkeypatch):
    """go(route, model): process one PDF with new file content."""
    history = History(":memory:")
    count = iter(range(100))

    def run(route, model=None, page=PAGE, name=None, save=True):
        path = tmp_path / "a.pdf"
        path.write_bytes((name or f"file {next(count)}").encode())
        monkeypatch.setattr(pipeline, "route_pdf", lambda _p: (route, page))

        def make():
            assert model is not None, "the model must not be needed here"
            return model

        return pipeline.process(path, make, history, save=save)

    run.history = history
    yield run
    history.close()


LLM = Route("llm", reason="no embedded XML")


def test_good_xml_is_ok_and_needs_no_model(go):
    r = go(Route("xml", inv()))
    assert (r.status, r.source, r.cost_usd, r.reasons) == ("ok", "xml", 0.0, [])
    assert go.history.rows() == [(1, "ok", inv())]


def test_wrong_xml_goes_to_a_human_and_is_not_repaired(go):
    r = go(Route("xml", inv(gross_total=D("120.00"))))
    assert r.status == "review" and len(r.reasons) == 1


def test_conflict_between_xml_and_page_needs_review(go):
    r = go(Route("xml", inv(), conflicts=["gross total 119 is not on the page"]))
    assert r.status == "review"


def test_model_answer_is_repaired(go):
    model = FakeModel(inv(gross_total=D("19.00")), inv())
    r = go(LLM, model)
    assert (r.status, r.source, model.calls) == ("ok", "fake", 2)
    assert r.invoice == inv() and r.cost_usd == pytest.approx(0.02)


def test_failed_repair_needs_review(go):
    bad = inv(gross_total=D("19.00"))
    r = go(LLM, FakeModel(bad, bad, bad))
    assert r.status == "review" and r.invoice == bad


def test_missing_values_need_review(go):
    r = go(LLM, FakeModel(inv(invoice_number=None)))
    assert r.status == "review" and r.reasons == ["invoice_number is missing"]


def test_no_answer_is_saved_for_a_human(go):
    r = go(LLM, FakeModel("refusal"))
    assert r.status == "review" and len(r.reasons) == 1
    assert go.history.rows()[0][1] == "review"


def test_scan_is_not_sent_to_the_model(go):
    assert go(LLM, page="  \n ").status == "review"


def test_api_error_saves_nothing(go):
    with pytest.raises(IndexError):
        go(LLM, FakeModel())
    assert go.history.rows() == []


def test_same_file_is_not_read_again(go):
    go(LLM, FakeModel(inv()), name="same")
    r = go(LLM, name="same")
    assert r.status == "duplicate" and r.cost_usd == 0
    assert len(go.history.rows()) == 1


def test_same_invoice_in_another_file_is_a_duplicate(go):
    go(Route("xml", inv()))
    assert go(LLM, FakeModel(inv())).status == "duplicate"


def test_new_iban_of_a_known_seller_needs_review(go):
    go(Route("xml", inv()))
    new = {"invoice_number": "RE-2", "issue_date": date(2026, 4, 5)}
    r = go(Route("xml", inv(**new, iban="DE75512108001245126199")))
    assert r.status == "review"
    assert r.reasons == ["new IBAN DE75512108001245126199 for a known seller"]


def test_without_saving(go):
    go(Route("xml", inv()), save=False)
    assert go.history.rows() == []


def test_two_invoices_in_one_pdf_need_review(go):
    r = go(
        LLM, FakeModel(inv()), page=PAGE + "\nRechnungsnummer: RE-1\nRechnung Nr. RE-2"
    )
    assert r.status == "review" and "2 invoice numbers" in r.reasons[0]


def test_line_prices_with_vat_are_ok(go):
    lines = [LineItem(name="Toner", net_amount=D("119.00"), vat_rate=D(19))]
    model = FakeModel(inv(lines=lines))
    r = go(LLM, model)
    assert (r.status, model.calls) == ("ok", 1)
    assert r.invoice.lines[0].net_amount == D("100.00")
    assert "line prices include VAT: converted to net" in r.steps
