"""Run an extractor over the dataset and write a report.

Results go to runs/<run_name>/predictions.jsonl, one line per invoice, so an
interrupted run resumes where it stopped and costs nothing twice.
"""

from __future__ import annotations

import hashlib
import json
import statistics
import threading
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path

from .evaluate import LINE_FIELDS, accuracy, compare
from .extract import Extraction, Extractor, Usage
from .repair import accept_repair, outcome_changes, repair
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
    ids = [r["id"] for r in rows]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate ids in the manifest: invoices overwrite each other")
    rows = [r for r in rows if not r["excluded"]]
    # Stable pseudo-random order, so --limit N always takes the same sample.
    return sorted(rows, key=lambda r: hashlib.sha256(r["id"].encode()).hexdigest())


class GoldExtractor:
    """Returns the gold label. Sanity check for the harness: must score 100%."""

    name = "gold-oracle"

    def __init__(self, dataset: Path = DATASET):
        self.dataset = dataset

    def extract_id(self, doc_id: str) -> Extraction:
        inv = Invoice.model_validate_json(
            (self.dataset / "gold" / f"{doc_id}.json").read_text(encoding="utf-8")
        )
        return Extraction(inv, None, Usage(self.name, 0, 0, 0.0, 0.0))

    def extract(self, text: str) -> Extraction:
        raise NotImplementedError("GoldExtractor is keyed by document id")


def run(
    extractor: Extractor,
    run_name: str,
    limit: int | None = None,
    dataset: Path = DATASET,
    unique: bool = False,
    workers: int = 4,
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
    todo = [r for r in rows if r["id"] not in done]
    texts = {
        r["id"]: (dataset / "text" / f"{r['id']}.txt").read_text(encoding="utf-8")
        for r in todo
    }

    def work(row: dict) -> tuple[dict, Extraction | None, str | None]:
        try:
            if isinstance(extractor, GoldExtractor):
                # Keyed by id: different PDFs can share identical visible text.
                return row, extractor.extract_id(row["id"]), None
            return row, extractor.extract(texts[row["id"]]), None
        except Exception as exc:  # noqa: BLE001 - one bad call must not kill a paid run
            return row, None, f"{type(exc).__name__}: {exc}"

    lock = threading.Lock()
    with (
        pred_file.open("a", encoding="utf-8") as fh,
        ThreadPoolExecutor(max_workers=workers) as pool,
    ):
        for n, (row, ex, err) in enumerate(pool.map(work, todo), 1):
            if ex is None:
                print(f"[{n}/{len(todo)}] {row['id']}: ERROR {err}")
                continue
            record = {
                "id": row["id"],
                "content_key": row["content_key"],
                "prediction": json.loads(ex.invoice.model_dump_json()),
                # The untouched model answer, to tell reading from conversion errors.
                "raw": ex.raw.model_dump() if ex.raw else None,
                "usage": asdict(ex.usage),
                "error": ex.error,
            }
            with lock:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")
                fh.flush()
            print(
                f"[{n}/{len(todo)}] {row['id'][:60]} {ex.usage.latency_s:.1f}s ${ex.usage.cost_usd:.4f}"
            )
    return out_dir


def report(run_dir: Path, dataset: Path = DATASET, strict: bool = False) -> dict:
    """strict=True: uncorrected gold and only the rules fixed before any model ran."""
    preds = [
        json.loads(line)
        for line in (run_dir / "predictions.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line
    ]
    # From the manifest, not from the saved answer: the key was corrected later.
    keys = {r["id"]: r["content_key"] for r in load_manifest(dataset)}
    header = defaultdict(Counter)
    lines = defaultdict(Counter)
    doc_all_correct = []
    group_scores: dict[str, list[float]] = defaultdict(list)
    gold_lines = pred_lines = matched_lines = 0
    for p in preds:
        gold = Invoice.model_validate_json(
            (
                dataset / ("gold_raw" if strict else "gold") / f"{p['id']}.json"
            ).read_text(encoding="utf-8")
        )
        page = (dataset / "text" / f"{p['id']}.txt").read_text(encoding="utf-8")
        res = compare(gold, Invoice.model_validate(p["prediction"]), page, strict)
        for f, outcome in res.header.items():
            header[f][outcome] += 1
        for f, c in res.lines.items():
            lines[f].update(c)
        gold_lines += res.gold_lines
        # Profiles without lines (MINIMUM, BASIC WL) cannot judge extra lines.
        pred_lines += res.pred_lines if (res.gold_lines or strict) else 0
        matched_lines += res.matched_lines
        doc_all_correct.append(res.header_all_correct)
        scored = [
            o
            for o in res.header.values()
            if o not in ("absent", "unverifiable", "hallucinated")
        ]
        if scored:
            group_scores[keys[p["id"]]].append(
                sum(o == "correct" for o in scored) / len(scored)
            )

    total_header = sum((header[f] for f in HEADER_FIELDS), Counter())
    total_lines = sum((lines[f] for f in LINE_FIELDS), Counter())
    latencies = [p["usage"]["latency_s"] for p in preds]
    costs = [p["usage"]["cost_usd"] for p in preds]
    summary = {
        "run": run_dir.name + (" (strict)" if strict else ""),
        "invoices": len(preds),
        "errors": sum(1 for p in preds if p["error"]),
        "header_field_accuracy": accuracy(total_header),
        "header_field_accuracy_per_content": statistics.mean(
            statistics.mean(v) for v in group_scores.values()
        )
        if group_scores
        else None,
        "hallucinated_fields": total_header["hallucinated"],
        "unverifiable_fields": total_header["unverifiable"],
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
    (run_dir / ("report_strict.json" if strict else "report.json")).write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    return summary


def repair_run(
    extractor, source: Path, dataset: Path = DATASET, workers: int = 4
) -> tuple[Path, list[dict]]:
    """Run the repair loop on the saved answers of a run (no new first read).

    Writes runs/<source>_repaired and returns one row per invoice with an alarm.
    """
    lines = (source / "predictions.jsonl").read_text(encoding="utf-8").splitlines()
    records = [json.loads(line) for line in lines if line]

    def page_of(rec: dict) -> str:
        return (dataset / "text" / f"{rec['id']}.txt").read_text(encoding="utf-8")

    # Fail here, before any paid call, if accept_repair is not written yet.
    first = Invoice.model_validate(records[0]["prediction"])
    accept_repair(first, first, page_of(records[0]))

    def work(rec: dict):
        inv = Invoice.model_validate(rec["prediction"])
        try:
            return repair(extractor, page_of(rec), inv)
        except Exception as exc:  # noqa: BLE001 - one bad call must not kill a paid run
            print(f"{rec['id']}: ERROR {type(exc).__name__}: {exc}")
            return None

    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(work, records))

    rows = []
    out_dir = source.with_name(source.name + "_repaired")
    out_dir.mkdir(exist_ok=True)
    with (out_dir / "predictions.jsonl").open("w", encoding="utf-8") as fh:
        for rec, res in zip(records, results, strict=True):
            if res is None or res.status == "clean":
                new = rec if res else {**rec, "repair": {"status": "error"}}
                fh.write(json.dumps(new, ensure_ascii=False) + "\n")
                continue
            # The usage of a repaired invoice covers the first read and all repairs.
            usage = dict(rec["usage"])
            for u in res.usages:
                for k in ("input_tokens", "output_tokens", "latency_s", "cost_usd"):
                    usage[k] += getattr(u, k)
            gold = Invoice.model_validate_json(
                (dataset / "gold" / f"{rec['id']}.json").read_text(encoding="utf-8")
            )
            before = Invoice.model_validate(rec["prediction"])
            changes = outcome_changes(gold, before, res.invoice, page_of(rec))
            row = {
                "id": rec["id"],
                "content_key": rec["content_key"],
                "status": res.status,
                "rounds": len(res.usages),
                "fixed": changes["fixed"],
                "broken": changes["broken"],
                "cost_usd": sum(u.cost_usd for u in res.usages),
                "alarms": res.alarms,
            }
            rows.append(row)
            new = {
                **rec,
                "prediction": json.loads(res.invoice.model_dump_json()),
                "usage": usage,
                "repair": row,
            }
            fh.write(json.dumps(new, ensure_ascii=False) + "\n")
    return out_dir, rows
