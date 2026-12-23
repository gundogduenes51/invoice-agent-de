"""Score saved runs on the same 70 distinct invoices, without calling a model.

Writes runs/<name>_d70 for each run and prints one table (strict / corrected),
plus a paired bootstrap over invoices: how sure is the gap to the first run?
Usage: uv run python scripts/compare_models.py runs/<sonnet run> runs/<other> [...]
"""

import json
import random
import sys
from pathlib import Path

from invoice_agent_de.evaluate import compare
from invoice_agent_de.runner import DATASET, load_manifest, report
from invoice_agent_de.schema import Invoice

seen: set[str] = set()
ids = [
    r["id"]
    for r in load_manifest()
    if not (r["content_key"] in seen or seen.add(r["content_key"]))
]


def header_counts(run: Path) -> list[tuple[int, int]]:
    """(correct, scored) header fields per invoice, in the order of ids."""
    rows = [json.loads(x) for x in (run / "predictions.jsonl").open(encoding="utf-8")]
    preds = {r["id"]: Invoice.model_validate(r["prediction"]) for r in rows}
    out = []
    for i in ids:
        gold = (DATASET / "gold" / f"{i}.json").read_text(encoding="utf-8")
        page = (DATASET / "text" / f"{i}.txt").read_text(encoding="utf-8")
        res = compare(Invoice.model_validate_json(gold), preds[i], page, False)
        o = [
            x
            for x in res.header.values()
            if x not in ("absent", "unverifiable", "hallucinated")
        ]
        out.append((sum(x == "correct" for x in o), len(o)))
    return out


first = None
for name in sys.argv[1:]:
    source = Path(name)
    rows = [
        json.loads(x) for x in (source / "predictions.jsonl").open(encoding="utf-8")
    ]
    by_id = {r["id"]: r for r in rows}
    out = source.with_name(source.name + "_d70")
    out.mkdir(exist_ok=True)
    with (out / "predictions.jsonl").open("w", encoding="utf-8") as fh:
        for i in ids:
            fh.write(json.dumps(by_id[i], ensure_ascii=False) + "\n")
    c, s = report(out), report(out, strict=True)
    print(f"\n{source.name}: {c['invoices']} invoices")
    for key in (
        "header_field_accuracy",
        "docs_all_header_correct",
        "line_recall",
        "line_field_accuracy",
    ):
        print(f"  {key:26} strict {s[key]:.1%}  corrected {c[key]:.1%}")
    print(
        f"  extra values {c['hallucinated_fields']}, p50 {c['latency_p50_s']:.1f} s, "
        f"${c['cost_per_1000_usd']:.2f} / 1000"
    )
    counts = header_counts(source)
    if first is None:
        first = counts
        continue
    rng, gaps = random.Random(0), []
    for _ in range(5000):
        pick = rng.choices(range(len(ids)), k=len(ids))
        a, b = (
            sum(x[i][0] for i in pick) / sum(x[i][1] for i in pick)
            for x in (first, counts)
        )
        gaps.append(a - b)
    gaps.sort()
    print(
        f"  first run minus this one, header: 95% interval "
        f"{gaps[125]:+.1%} to {gaps[4874]:+.1%}"
    )
