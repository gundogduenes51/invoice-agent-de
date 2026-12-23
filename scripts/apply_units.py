"""Apply the unit lookup to a saved run, without calling a model again.

Writes runs/<name>_units; the original run stays as it is.
Usage: uv run python scripts/apply_units.py runs/<name> [...]
"""

import json
import sys
from pathlib import Path

from invoice_agent_de.runner import report
from invoice_agent_de.units import to_unit_code

for name in sys.argv[1:]:
    source = Path(name)
    out = source.with_name(source.name + "_units")
    out.mkdir(exist_ok=True)
    changed = 0
    with (out / "predictions.jsonl").open("w", encoding="utf-8") as fh:
        for row in (source / "predictions.jsonl").read_text("utf-8").splitlines():
            record = json.loads(row)
            for line in record["prediction"]["lines"]:
                code = to_unit_code(line["unit_code"])
                changed += code != line["unit_code"]
                line["unit_code"] = code
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(f"{source.name}: {changed} units converted")
    for strict in (False, True):
        before, after = report(source, strict=strict), report(out, strict=strict)
        for key in ("header_field_accuracy", "line_recall", "line_field_accuracy"):
            print(f"  strict={strict} {key}: {before[key]:.3f} -> {after[key]:.3f}")
        unit = [r["per_line_field"]["unit_code"]["accuracy"] for r in (before, after)]
        print(f"  strict={strict} unit_code: {unit[0]:.3f} -> {unit[1]:.3f}")
