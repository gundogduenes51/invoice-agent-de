from __future__ import annotations

import json
from pathlib import Path

import typer
from dotenv import load_dotenv
from rich.console import Console
from rich.table import Table

app = typer.Typer(
    help="Extract and check German invoices; evaluate extractors on ZUGFeRD gold labels."
)
console = Console()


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
        ..., help="haiku, sonnet, a Claude model id, or 'gold' (harness sanity check)"
    ),
    limit: int = typer.Option(
        None, help="Only the first N invoices of the fixed sample order"
    ),
    effort: str = typer.Option("medium", help="Claude effort: low, medium, high"),
    unique: bool = typer.Option(
        False, help="One PDF per distinct invoice (72 instead of 190)"
    ),
    workers: int = typer.Option(4, help="Parallel requests"),
    run_name: str = typer.Option(
        None, help="Output folder under runs/ (default derived from model)"
    ),
) -> None:
    """Run an extractor over the dataset and print the scores."""
    from .runner import GoldExtractor, report, run

    load_dotenv()
    if model == "gold":
        extractor = GoldExtractor()
    else:
        from .extract import ClaudeExtractor

        extractor = ClaudeExtractor(model, effort=effort)
    name = (
        run_name
        or f"{extractor.name.replace('@', '_')}{'_unique' if unique else ''}{f'_n{limit}' if limit else ''}"
    )
    run_dir = run(extractor, name, limit=limit, unique=unique, workers=workers)
    print_report(report(run_dir))


@app.command()
def show(run_dir: Path) -> None:
    """Print the report of an existing run."""
    from .runner import report

    print_report(report(run_dir))


@app.command()
def gold(pdf: Path) -> None:
    """Print the gold label read from a ZUGFeRD PDF's embedded XML."""
    from .gold import gold_from_pdf

    console.print_json(json.loads(gold_from_pdf(pdf.read_bytes()).model_dump_json()))


def main() -> None:
    app()
