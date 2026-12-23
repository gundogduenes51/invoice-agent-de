"""Count validator alarms on the gold labels and on a run's predictions.

Usage: python scripts/check_validators.py [runs/<name>]
An alarm on gold is a false alarm of the rule (or a broken sample invoice).
"""

import json
import sys
from pathlib import Path

from invoice_agent_de.runner import DATASET, load_manifest
from invoice_agent_de.schema import Invoice
from invoice_agent_de.validate import CHECKS

gold = {
    r["id"]: Invoice.model_validate_json(
        (DATASET / "gold" / f"{r['id']}.json").read_text(encoding="utf-8")
    )
    for r in load_manifest()
}
sets = {"gold": gold}
if len(sys.argv) > 1:
    lines = (
        (Path(sys.argv[1]) / "predictions.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    )
    preds = [json.loads(line) for line in lines]
    sets[sys.argv[1]] = {
        p["id"]: Invoice.model_validate(p["prediction"]) for p in preds
    }

for name, invoices in sets.items():
    print(f"== {name} ({len(invoices)} invoices)")
    for check in CHECKS:
        alarms = {i: m for i, inv in invoices.items() if (m := check(inv))}
        print(f"{check.__name__}: {len(alarms)}")
        if check.__name__ in ("check_totals", "check_lines_sum"):
            for i, msg in alarms.items():
                print(f"   {i[-50:]}: {msg}")
