"""Count how many PDFs of the corpus need no model call, and why the others do.

Not an accuracy test: the gold labels come from the same XML.
Usage: uv run python scripts/check_router.py
"""

from __future__ import annotations

from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from build_dataset import RAW, candidate_pdfs

from invoice_agent_de.ingest import sha256
from invoice_agent_de.router import route_pdf


def work(path: Path):
    try:
        r, _ = route_pdf(path)
        return path, r.source, r.reason, r.conflicts
    except Exception as exc:  # noqa: BLE001 - some sample PDFs are damaged
        return path, "error", type(exc).__name__, []


def main() -> None:
    paths = {sha256(p.read_bytes()): p for p in reversed(candidate_pdfs())}
    with ProcessPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(work, sorted(paths.values()), chunksize=8))
    print(f"{len(rows)} different PDFs")
    counts = Counter((s, why, bool(c)) for _, s, why, c in rows)
    for (source, why, review), n in counts.most_common():
        print(f"{n:4} {source} {why}{'needs review' if review else ''}")
    for path, _, _, conflicts in rows:
        if conflicts:
            print(f"  {path.relative_to(RAW).as_posix()[-60:]}: {'; '.join(conflicts)}")


if __name__ == "__main__":
    main()
