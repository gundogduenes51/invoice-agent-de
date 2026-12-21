"""Run an extractor over the dataset and write a report.

Results go to runs/<run_name>/predictions.jsonl, one line per invoice, so an
interrupted run resumes where it stopped and costs nothing twice.
"""

from __future__ import annotations

import hashlib
import json
import statistics
from collections import Counter, defaultdict
from dataclasses import asdict
from pathlib import Path

from .evaluate import LINE_FIELDS, accuracy, compare
from .extract import Extraction, Extractor, Usage
from .schema import HEADER_FIELDS, Invoice

ROOT = Path(__file__).resolve().parents[2]
DATASET = ROOT / "data" / "dataset"
RUNS = ROOT / "runs"


def load_manifest(dataset: Path = DATASET) -> list[dict]:
    rows = [
        json.loads(line)
        for line in (dataset / "manifest.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    rows = [r for r in rows if not r["excluded"]]
    # Stable pseudo-random order, so --limit N always takes the same sample.
    return sorted(rows, key=lambda r: hashlib.sha256(r["id"].encode()).hexdigest())


class GoldExtractor:
    """Returns the gold label. Sanity check for the harness: must score 100%."""

    name = "gold-oracle"

    def __init__(self, dataset: Path = DATASET):
        self.dataset = dataset
        self._by_text: dict[str, str] = {}

    def extract(self, text: str) -> Extraction:
        doc_id = self._by_text[text]
        inv = Invoice.model_validate_json(
            (self.dataset / "gold" / f"{doc_id}.json").read_text(encoding="utf-8")
        )
        return Extraction(inv, None, Usage(self.name, 0, 0, 0.0, 0.0))


def run(
    extractor: Extractor,
    run_name: str,
    limit: int | None = None,
    dataset: Path = DATASET,
    unique: bool = False,
) -> Path:
    out_dir = RUNS / run_name
    out_dir.mkdir(parents=True, exist_ok=True)
    pred_file = out_dir / "predictions.jsonl"
    done = set()
    if pred_file.exists():
        done = {
            json.loads(line)["id"]
            for line in pred_file.read_text(encoding="utf-8").splitlines()
            if line
        }

    rows = load_manifest(dataset)
    if unique:
        # One PDF per distinct invoice content: same coverage, a third of the cost.
        seen: set[str] = set()
        rows = [
            r
            for r in rows
            if not (r["content_key"] in seen or seen.add(r["content_key"]))
        ]
    rows = rows[:limit] if limit else rows
    with pred_file.open("a", encoding="utf-8") as fh:
        for i, row in enumerate(rows, 1):
            if row["id"] in done:
                continue
            text = (dataset / "text" / f"{row['id']}.txt").read_text(encoding="utf-8")
            if isinstance(extractor, GoldExtractor):
                extractor._by_text[text] = row["id"]
            try:
                ex = extractor.extract(text)
            except Exception as exc:  # noqa: BLE001 - one bad call must not kill a paid run
                print(
                    f"[{i}/{len(rows)}] {row['id']}: ERROR {type(exc).__name__}: {exc}"
                )
                continue
            fh.write(
                json.dumps(
                    {
                        "id": row["id"],
                        "content_key": row["content_key"],
                        "prediction": json.loads(ex.invoice.model_dump_json()),
                        "usage": asdict(ex.usage),
                        "error": ex.error,
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
            fh.flush()
            print(
                f"[{i}/{len(rows)}] {row['id'][:60]} {ex.usage.latency_s:.1f}s ${ex.usage.cost_usd:.4f}"
            )
    return out_dir


def report(run_dir: Path, dataset: Path = DATASET) -> dict:
    preds = [
        json.loads(line)
        for line in (run_dir / "predictions.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line
    ]
    header = defaultdict(Counter)
    lines = defaultdict(Counter)
    doc_all_correct = []
    group_scores: dict[str, list[float]] = defaultdict(list)
    gold_lines = pred_lines = matched_lines = 0
    for p in preds:
        gold = Invoice.model_validate_json(
            (dataset / "gold" / f"{p['id']}.json").read_text(encoding="utf-8")
        )
        res = compare(gold, Invoice.model_validate(p["prediction"]))
        for f, outcome in res.header.items():
            header[f][outcome] += 1
        for f, c in res.lines.items():
            lines[f].update(c)
        gold_lines += res.gold_lines
        pred_lines += res.pred_lines
        matched_lines += res.matched_lines
        doc_all_correct.append(res.header_all_correct)
        scored = [o for o in res.header.values() if o != "absent"]
        if scored:
            group_scores[p["content_key"]].append(
                sum(o == "correct" for o in scored) / len(scored)
            )

    total_header = sum((header[f] for f in HEADER_FIELDS), Counter())
    total_lines = sum((lines[f] for f in LINE_FIELDS), Counter())
    latencies = [p["usage"]["latency_s"] for p in preds]
    costs = [p["usage"]["cost_usd"] for p in preds]
    summary = {
        "run": run_dir.name,
        "invoices": len(preds),
        "errors": sum(1 for p in preds if p["error"]),
        "header_field_accuracy": accuracy(total_header),
        "header_field_accuracy_per_content": statistics.mean(
            statistics.mean(v) for v in group_scores.values()
        )
        if group_scores
        else None,
        "hallucinated_fields": total_header["hallucinated"],
        "docs_all_header_correct": sum(doc_all_correct) / len(doc_all_correct)
        if doc_all_correct
        else None,
        "line_recall": matched_lines / gold_lines if gold_lines else None,
        "line_precision": matched_lines / pred_lines if pred_lines else None,
        "line_field_accuracy": accuracy(total_lines),
        "latency_p50_s": statistics.median(latencies) if latencies else None,
        "latency_p95_s": statistics.quantiles(latencies, n=20)[-1]
        if len(latencies) >= 20
        else max(latencies, default=None),
        "cost_per_1000_usd": 1000 * statistics.mean(costs) if costs else None,
        "per_field": {
            f: {"accuracy": accuracy(header[f]), **header[f]} for f in HEADER_FIELDS
        },
        "per_line_field": {
            f: {"accuracy": accuracy(lines[f]), **lines[f]} for f in LINE_FIELDS
        },
    }
    (run_dir / "report.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    return summary
