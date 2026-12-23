"""The MCP server, called by a real MCP client in memory."""

from datetime import date
from decimal import Decimal

import pytest
from mcp import Client

from invoice_agent_de import server
from invoice_agent_de.pipeline import Result
from invoice_agent_de.schema import Invoice

INV = Invoice(
    invoice_number="RE-1",
    issue_date=date(2026, 3, 5),
    seller_name="Müller GmbH",
    iban="DE89370400440532013000",
    gross_total=Decimal("119.00"),
)


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def inbox(tmp_path, monkeypatch):
    box = tmp_path / "inbox"
    box.mkdir()
    (box / "rechnung.pdf").write_bytes(b"%PDF")
    (box / "SCAN.PDF").write_bytes(b"%PDF")
    (box / "notizen.txt").write_text("x")
    (box / "ordner.pdf").mkdir()
    (tmp_path / "geheim.pdf").write_bytes(b"%PDF")
    (tmp_path / "inbox2").mkdir()
    (tmp_path / "inbox2" / "fremd.pdf").write_bytes(b"%PDF")
    monkeypatch.setattr(server, "INBOX", box)
    monkeypatch.setattr(server, "HISTORY", tmp_path / "h.db")
    return box


# ---- safe_path


@pytest.mark.parametrize("name", ["rechnung.pdf", "SCAN.PDF"])
def test_safe_path_accepts_pdfs_in_the_inbox(inbox, name):
    assert server.safe_path(name, inbox) == (inbox / name).resolve()


@pytest.mark.parametrize(
    "name", ["../geheim.pdf", "../inbox2/fremd.pdf", "x/../../geheim.pdf"]
)
def test_safe_path_does_not_leave_the_inbox(inbox, name):
    assert server.safe_path(name, inbox) is None


def test_safe_path_refuses_a_full_path_elsewhere(inbox):
    other = inbox.parent / "geheim.pdf"
    assert server.safe_path(str(other), inbox) is None


@pytest.mark.parametrize("name", ["notizen.txt", "gibtsnicht.pdf", "ordner.pdf", ""])
def test_safe_path_refuses_other_files(inbox, name):
    assert server.safe_path(name, inbox) is None


# ---- the tools, as an assistant sees them


@pytest.mark.anyio
async def test_assistant_gets_three_tools_and_cannot_approve():
    async with Client(server.mcp) as client:
        tools = (await client.list_tools()).tools
    assert {t.name for t in tools} == {"list_pdfs", "check_invoice", "list_processed"}


@pytest.mark.anyio
async def test_list_pdfs(inbox):
    async with Client(server.mcp) as client:
        r = await client.call_tool("list_pdfs", {})
    assert sorted(r.structured_content["result"]) == ["SCAN.PDF", "rechnung.pdf"]


@pytest.mark.anyio
async def test_check_invoice_hides_the_iban(inbox, monkeypatch):
    monkeypatch.setattr(server, "safe_path", lambda name, box: box / name)
    monkeypatch.setattr(
        server, "process", lambda *a: Result("ok", INV, "xml", history_id=1)
    )
    async with Client(server.mcp) as client:
        r = await client.call_tool("check_invoice", {"filename": "rechnung.pdf"})
    assert not r.is_error
    assert r.structured_content["status"] == "ok"
    assert r.structured_content["gross_total"] == "119.00"
    assert INV.iban not in r.content[0].text


@pytest.mark.anyio
async def test_refused_file_and_crash_are_errors_without_details(inbox, monkeypatch):
    def crash(*_a):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(server, "process", crash)
    async with Client(server.mcp) as client:
        monkeypatch.setattr(server, "safe_path", lambda name, box: None)
        refused = await client.call_tool("check_invoice", {"filename": "../x.pdf"})
        monkeypatch.setattr(server, "safe_path", lambda name, box: box / name)
        crashed = await client.call_tool("check_invoice", {"filename": "a.pdf"})
    assert refused.is_error and "list_pdfs" in refused.content[0].text
    assert crashed.is_error and "RuntimeError" in crashed.content[0].text
    assert "secret detail" not in crashed.content[0].text


@pytest.mark.anyio
async def test_list_processed_filters_by_status(inbox):
    h = server.History(server.HISTORY)
    h.add(INV, "h1", "ok")
    h.add(INV, "h2", "review")
    h.close()
    async with Client(server.mcp) as client:
        r = await client.call_tool("list_processed", {"status": "review"})
        wrong = await client.call_tool("list_processed", {"status": "paid"})
    assert [x["id"] for x in r.structured_content["result"]] == [2]
    assert wrong.is_error
