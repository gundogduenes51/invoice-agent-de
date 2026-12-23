from __future__ import annotations

import sys
from pathlib import Path

import typer
from dotenv import load_dotenv
from rich.console import Console
from rich.table import Table

app = typer.Typer(
    help="Extract and check German invoices; evaluate extractors on ZUGFeRD gold labels."
)
console = Console()


def make_extractor(model: str, effort: str):
    """Claude for "haiku", "sonnet" or a claude-* id; every other name is Ollama."""
    if model in ("haiku", "sonnet") or model.startswith("claude-"):
        from .extract import ClaudeExtractor

        return ClaudeExtractor(model, effort=effort)
    from .local import OllamaExtractor

    return OllamaExtractor(model)


def _pct(v: float | None) -> str:
    return "-" if v is None else f"{100 * v:.1f}%"


def print_report(s: dict) -> None:
    t = Table(
        title=f"run: {s['run']}  ({s['invoices']} invoices, {s['errors']} errors)"
    )
    t.add_column("metric")
    t.add_column("value", justify="right")
    t.add_row("header field accuracy", _pct(s["header_field_accuracy"]))
    t.add_row("  per distinct invoice", _pct(s["header_field_accuracy_per_content"]))
    t.add_row(
        "invoices with all header fields right", _pct(s["docs_all_header_correct"])
    )
    t.add_row("hallucinated fields", str(s["hallucinated_fields"]))
    t.add_row("unscored: gold not on page", str(s.get("unverifiable_fields", 0)))
    t.add_row(
        "line recall / precision",
        f"{_pct(s['line_recall'])} / {_pct(s['line_precision'])}",
    )
    t.add_row("line field accuracy", _pct(s["line_field_accuracy"]))
    t.add_row(
        "latency p50 / p95",
        f"{s['latency_p50_s'] or 0:.2f}s / {s['latency_p95_s'] or 0:.2f}s",
    )
    t.add_row("cost per 1000 invoices", f"${s['cost_per_1000_usd'] or 0:.2f}")
    console.print(t)
    f = Table(title="per field")
    for c in (
        "field",
        "accuracy",
        "correct",
        "wrong",
        "missed",
        "hallucinated",
        "unverif.",
    ):
        f.add_column(c, justify="right" if c != "field" else "left")
    for name, v in {
        **s["per_field"],
        **{f"line.{k}": v for k, v in s["per_line_field"].items()},
    }.items():
        f.add_row(
            name,
            _pct(v["accuracy"]),
            *(
                str(v.get(k, 0))
                for k in ("correct", "wrong", "missed", "hallucinated", "unverifiable")
            ),
        )
    console.print(f)


@app.command()
def eval(
    model: str = typer.Option(
        ..., help="haiku, sonnet, granite, qwen, a model id, or 'gold' (harness check)"
    ),
    limit: int = typer.Option(
        None, help="Only the first N invoices of the fixed sample order"
    ),
    effort: str = typer.Option("medium", help="Claude effort: low, medium, high"),
    unique: bool = typer.Option(
        False, help="One PDF per distinct invoice (70 instead of 190)"
    ),
    workers: int = typer.Option(4, help="Parallel requests"),
    run_name: str = typer.Option(
        None, help="Output folder under runs/ (default derived from model)"
    ),
    dataset: Path = typer.Option(  # noqa: B008
        None, help="Another dataset folder, e.g. a held-out one"
    ),
) -> None:
    """Run an extractor over the dataset and print the scores."""
    from .runner import DATASET, GoldExtractor, report, run

    dataset = dataset or DATASET

    load_dotenv()
    if model == "gold":
        extractor = GoldExtractor(dataset)
    else:
        extractor = make_extractor(model, effort)
    name = (
        run_name
        or f"{extractor.name.replace('@', '_')}{'_unique' if unique else ''}{f'_n{limit}' if limit else ''}"
    )
    run_dir = run(
        extractor, name, limit=limit, dataset=dataset, unique=unique, workers=workers
    )
    print_report(report(run_dir, dataset))


@app.command()
def show(
    run_dir: Path,
    strict: bool = typer.Option(
        False, help="Uncorrected gold, only rules fixed before any model ran"
    ),
) -> None:
    """Print the report of an existing run."""
    from .runner import report

    print_report(report(run_dir, strict=strict))


@app.command()
def repair(
    run_dir: Path,
    model: str = typer.Option(
        "haiku", help="haiku, sonnet, granite, qwen or a model id"
    ),
    effort: str = typer.Option("medium", help="Claude effort: low, medium, high"),
) -> None:
    """Send the invoices of a run that failed a check back to the model."""
    from .runner import repair_run, report

    load_dotenv()
    out_dir, rows = repair_run(make_extractor(model, effort), run_dir)
    for r in rows:
        console.print(
            f"{r['status']:<12} rounds={r['rounds']} fixed={r['fixed']} "
            f"broken={r['broken']}  {r['id'][-55:]}"
        )
    console.print(
        f"{len(rows)} invoices with alarms "
        f"({len({r['content_key'] for r in rows})} distinct), "
        f"{sum(r['status'] == 'repaired' for r in rows)} repaired, "
        f"values fixed {sum(r['fixed'] for r in rows)}, "
        f"broken {sum(r['broken'] for r in rows)}, "
        f"cost ${sum(r['cost_usd'] for r in rows):.4f}"
    )
    print_report(report(out_dir))


@app.command()
def extract(
    pdf: Path,
    model: str = typer.Option(
        "haiku", help="haiku, sonnet, granite, qwen or a model id"
    ),
    effort: str = typer.Option("medium", help="Claude effort: low, medium, high"),
    show_text: bool = typer.Option(
        False, "--show-text", help="Also print the text sent to the model"
    ),
) -> None:
    """Extract one PDF with the LLM (the embedded XML is never used)."""
    from .extract import compact
    from .ingest import pdf_text

    load_dotenv()
    text, _pages = pdf_text(pdf)
    if show_text:
        console.rule("text sent to the model")
        console.print(compact(text), markup=False, highlight=False)
    ex = make_extractor(model, effort).extract(text)
    console.rule("model output")
    console.print_json(ex.invoice.model_dump_json())
    u = ex.usage
    console.print(
        f"{u.model}: {u.input_tokens} input + {u.output_tokens} output tokens, "
        f"{u.latency_s:.1f}s, ${u.cost_usd:.5f}"
        + (f"  ERROR {ex.error}" if ex.error else "")
    )


@app.command()
def gold(pdf: Path) -> None:
    """Print the gold label read from a ZUGFeRD PDF's embedded XML."""
    from .gold import gold_from_pdf

    console.print_json(gold_from_pdf(pdf.read_bytes()).model_dump_json())


@app.command()
def route(pdf: Path) -> None:
    """Show whether a PDF is read from its embedded XML or needs the model."""
    from .router import route_pdf

    r, _page = route_pdf(pdf)
    console.print(f"source: {r.source}" + (f" ({r.reason})" if r.reason else ""))
    for c in r.conflicts:
        console.print(f"needs review: {c}", markup=False)


@app.command()
def process(
    pdf: Path,
    model: str = typer.Option(
        "haiku", help="haiku, sonnet, granite, qwen or a model id"
    ),
    effort: str = typer.Option("medium", help="Claude effort: low, medium, high"),
    save: bool = typer.Option(True, help="Remember the invoice in the history"),
) -> None:
    """Read, check and compare one invoice: ok, review or duplicate."""
    from .history import History
    from .pipeline import process as run_pipeline

    load_dotenv()
    h = History()
    try:
        r = run_pipeline(pdf, lambda: make_extractor(model, effort), h, save=save)
    except Exception as exc:
        console.print(
            f"ERROR, not processed: {type(exc).__name__}: {exc}", markup=False
        )
        raise typer.Exit(1) from exc
    finally:
        h.close()

    for n, step in enumerate(r.steps, 1):
        console.print(f"{n}. {step}", markup=False)
    if r.invoice != type(r.invoice)():
        console.print_json(r.invoice.model_dump_json(exclude_none=True))
    number = f"  (#{r.history_id})" if r.history_id else ""
    console.print(f"{r.status.upper()}{number}  cost ${r.cost_usd:.5f}", markup=False)
    for reason in r.reasons:
        console.print(f"- {reason}", markup=False)


@app.command()
def history() -> None:
    """List the processed invoices and their status."""
    from .history import History

    h = History()
    for i, status, inv in h.rows():
        console.print(
            f"#{i} {status:<9} {inv.seller_name} | {inv.invoice_number} | "
            f"{inv.issue_date} | {inv.gross_total}",
            markup=False,
        )
    h.close()


def _is_terminal() -> bool:
    # Windows reports the null device as a terminal, so stdin alone is not enough.
    return sys.stdin.isatty() and sys.stdout.isatty()


@app.command()
def approve(invoice_id: int) -> None:
    """Accept a marked invoice; its IBAN counts as known from now on.

    Asks for the invoice number, and only in a real terminal. This stops scripts
    and assistants that run commands in the background, but not every program
    with full access to this computer.
    """
    from .history import History

    if not _is_terminal():
        console.print("approve only works when a human types it in a terminal")
        raise typer.Exit(1)
    h = History()
    try:
        found = {i: (status, inv) for i, status, inv in h.rows()}.get(invoice_id)
        if found is None:
            console.print(f"no invoice #{invoice_id}")
            raise typer.Exit(1)
        status, inv = found
        console.print(
            f"#{invoice_id} {status} | {inv.seller_name} | {inv.invoice_number} | "
            f"{inv.issue_date} | {inv.gross_total} | IBAN {inv.iban}",
            markup=False,
        )
        for reason in h.reasons()[invoice_id]:
            console.print(f"- {reason}", markup=False)
        expected = inv.invoice_number or str(invoice_id)
        what = "invoice number" if inv.invoice_number else "id"
        if typer.prompt(f"Type the {what} to approve").strip() != expected:
            console.print("does not match, nothing changed")
            raise typer.Exit(1)
        h.approve(invoice_id)
        console.print(f"#{invoice_id} approved")
    finally:
        h.close()


@app.command()
def reject(invoice_id: int) -> None:
    """Refuse an invoice, or take back an approval. The record is kept."""
    from .history import History

    h = History()
    found = h.reject(invoice_id)
    h.close()
    console.print(f"#{invoice_id} rejected" if found else f"no invoice #{invoice_id}")
    if not found:
        raise typer.Exit(1)


@app.command()
def mcp() -> None:
    """Start the MCP server. A host such as Claude runs this, not a human."""
    from .server import mcp as server

    server.run()


def main() -> None:
    app()
