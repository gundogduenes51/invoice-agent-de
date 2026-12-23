"""One PDF from start to finish: route, read, check, repair, compare, save.

The result is never silently dropped or deleted. It is "ok", "review" (a human
should look, with the reasons) or "duplicate".
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from .consumer import check_one_invoice
from .extract import Extractor
from .history import History
from .ingest import sha256
from .repair import repair
from .router import Route, route_pdf
from .schema import Invoice
from .validate import validate

# The rules in validate.py skip missing values, so these are asked for explicitly.
REQUIRED = ("invoice_number", "issue_date", "seller_name", "gross_total")
MIN_TEXT = 50  # characters; below this the PDF is a scan without a text layer


@dataclass
class Result:
    status: str  # ok | review | duplicate
    invoice: Invoice = field(default_factory=Invoice)
    source: str = ""  # xml, or the name of the model
    reasons: list[str] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)  # what happened, for the user
    cost_usd: float = 0.0
    history_id: int | None = None


def process(
    path: Path,
    make_extractor: Callable[[], Extractor],
    history: History,
    save: bool = True,
) -> Result:
    """make_extractor is only called if the model is needed (no key for XML files).

    A failed API call raises and saves nothing, so the PDF can be sent again.
    """
    file_hash = sha256(path.read_bytes())
    known = history.find_file(file_hash)
    if known is not None:
        return Result(
            "duplicate",
            reasons=[f"the same file was processed before as #{known}"],
            steps=["same file as before: not read again"],
            history_id=known,
        )

    route, page = route_pdf(path)
    result = Result("ok", source=route.source)
    if route.source == "xml":
        result.invoice = route.invoice
        result.reasons += route.conflicts
        result.steps.append("read from the embedded XML, no model call")
    else:
        _read_with_model(route, page, make_extractor, result)

    if result.source != "none":
        inv = result.invoice
        missing = [f"{f} is missing" for f in REQUIRED if getattr(inv, f) is None]
        failed = validate(inv)
        result.reasons += missing + failed
        result.steps.append(f"checks: {len(missing) + len(failed)} problem(s)")

    findings = history.check(result.invoice)
    result.reasons += [f.message for f in findings]
    result.steps.append(f"compared with earlier invoices: {len(findings)} finding(s)")

    if any(f.kind == "duplicate" for f in findings):
        result.status = "duplicate"
    elif result.reasons:
        result.status = "review"
    if save:
        result.history_id = history.add(
            result.invoice, file_hash, result.status, result.reasons
        )
    return result


def _read_with_model(
    route: Route, page: str, make_extractor: Callable[[], Extractor], result: Result
) -> None:
    if len(page.strip()) < MIN_TEXT:
        result.source = "none"
        result.reasons.append("no readable text in the PDF, probably a scan")
        result.steps.append("no text layer: model not called")
        return

    if several := check_one_invoice(page):
        result.reasons.append(several)

    extractor = make_extractor()
    ex = extractor.extract(page)
    result.source = extractor.name
    result.cost_usd = ex.usage.cost_usd
    result.steps.append(f"{route.reason}: read by {extractor.name}")
    if ex.error:
        result.source = "none"
        result.reasons.append(f"the model gave no usable answer ({ex.error})")
        return

    fixed = repair(extractor, page, ex.invoice)
    result.invoice = fixed.invoice
    result.cost_usd += sum(u.cost_usd for u in fixed.usages)
    if fixed.gross_lines:
        result.steps.append("line prices include VAT: converted to net")
    if fixed.status != "clean":
        result.steps.append(
            f"repair loop: {fixed.status} after {len(fixed.usages)} extra call(s), "
            f"because {'; '.join(fixed.alarms)}"
        )
