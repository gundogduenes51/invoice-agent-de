"""Print every non-correct field of a run next to the gold value (error analysis).

Usage: uv run python scripts/diff_run.py runs/<run> [--field buyer_name] [--max 40]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from invoice_agent_de.evaluate import LINE_FIELDS, compare_value, match_lines
from invoice_agent_de.schema import HEADER_FIELDS, Invoice

DATASET = Path(__file__).resolve().parents[1] / "data" / "dataset"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir", type=Path)
    ap.add_argument("--field")
    ap.add_argument("--max", type=int, default=60)
    args = ap.parse_args()
    shown = 0
    for line in (
        (args.run_dir / "predictions.jsonl").read_text(encoding="utf-8").splitlines()
    ):
        p = json.loads(line)
        gold = Invoice.model_validate_json(
            (DATASET / "gold" / f"{p['id']}.json").read_text(encoding="utf-8")
        )
        pred = Invoice.model_validate(p["prediction"])
        page = (DATASET / "text" / f"{p['id']}.txt").read_text(encoding="utf-8")
        rows = []
        for f in HEADER_FIELDS:
            o = compare_value(f, getattr(gold, f), getattr(pred, f), page)
            if o not in ("correct", "absent"):
                rows.append((f, o, getattr(gold, f), getattr(pred, f)))
        for g, q in match_lines(gold.lines, pred.lines):
            for f in LINE_FIELDS:
                o = compare_value(f, getattr(g, f), getattr(q, f) if q else None)
                if o not in ("correct", "absent"):
                    rows.append(
                        (f"line.{f}", o, getattr(g, f), getattr(q, f) if q else None)
                    )
        rows = [r for r in rows if not args.field or r[0] == args.field]
        if not rows:
            continue
        print(f"== {p['id']}")
        for f, o, gv, pv in rows:
            print(f"   {f:20} {o:12} gold={gv!r:40.40} pred={pv!r:.40}")
        shown += 1
        if shown >= args.max:
            break


if __name__ == "__main__":
    main()
