"""Build the eval dataset from the cloned ZUGFeRD repositories.

For every PDF that the corpus marks as correct:
  1. extract the embedded XML and parse it into gold labels,
  2. extract the visible text (what the model will see),
  3. drop exact duplicates (same PDF bytes or same XML),
  4. write data/dataset/{manifest.jsonl, gold/*.json, text/*.txt}.

Usage: uv run python scripts/build_dataset.py [raw folder] [output folder]
"""

from __future__ import annotations

import json
import re
import shutil
import sys
from collections import Counter
from pathlib import Path

from invoice_agent_de.gold import (
    NoEmbeddedXML,
    content_key,
    extract_xml,
    parse_cii,
    use_page_label,
)
from invoice_agent_de.ingest import pdf_text, sha256

ROOT = Path(__file__).resolve().parents[1]
RAW = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / "data" / "raw"
OUT = Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else ROOT / "data" / "dataset"


def candidate_pdfs() -> list[Path]:
    pdfs = sorted(p for p in RAW.rglob("*") if p.suffix.lower() == ".pdf")
    keep = []
    for p in pdfs:
        rel = p.relative_to(RAW).as_posix().lower()
        if (
            "/fail" in rel
            or "/unstructured" in rel
            or "/attachments" in rel
            or "invalid" in rel
        ):
            continue
        keep.append(p)
    return keep


def slug(path: Path) -> str:
    rel = path.relative_to(RAW).with_suffix("").as_posix()
    return re.sub(r"[^A-Za-z0-9]+", "_", rel).strip("_")[:120]


def _nospace(s: str) -> str:
    return re.sub(r"\s+", "", s)


def main() -> int:
    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "gold").mkdir(parents=True)
    (OUT / "text").mkdir()
    (OUT / "gold_raw").mkdir()

    seen_pdf: dict[str, str] = {}
    seen_xml: dict[str, str] = {}
    stats: Counter[str] = Counter()
    manifest = []
    content_keys: set[str] = set()
    used_ids: set[str] = set()

    for path in candidate_pdfs():
        stats["candidates"] += 1
        data = path.read_bytes()
        pdf_hash = sha256(data)
        if pdf_hash in seen_pdf:
            stats["dup_pdf"] += 1
            continue
        seen_pdf[pdf_hash] = path.as_posix()

        try:
            xml = extract_xml(data)
        except (NoEmbeddedXML, Exception) as exc:  # noqa: BLE001 - corrupt sample PDFs raise anything
            stats["no_xml"] += 1
            print(
                f"skip (no xml): {path.relative_to(RAW)} [{type(exc).__name__}]",
                file=sys.stderr,
            )
            continue
        xml_hash = sha256(xml)
        if xml_hash in seen_xml:
            stats["dup_xml"] += 1
            continue
        seen_xml[xml_hash] = path.as_posix()

        try:
            corrections: list[str] = []
            gold = parse_cii(xml, corrections)
            if use_page_label(gold):
                corrections.append("page_differs_from_xml")
        except Exception as exc:  # noqa: BLE001
            stats["xml_parse_error"] += 1
            print(f"skip (xml parse): {path.relative_to(RAW)} [{exc}]", file=sys.stderr)
            continue

        try:
            text, pages = pdf_text(path)
        except Exception as exc:  # noqa: BLE001
            stats["text_error"] += 1
            print(f"skip (text): {path.relative_to(RAW)} [{exc}]", file=sys.stderr)
            continue

        doc_id = slug(path)
        if (
            doc_id in used_ids
        ):  # slugs are cut at 120 characters, so long paths can collide
            doc_id = f"{doc_id}_{pdf_hash[:8]}"
        used_ids.add(doc_id)
        flags = []
        if len(text.strip()) < 50:
            flags.append("no_text_layer")
        if gold.gross_total is None:
            flags.append("gold_missing_gross")
        if not gold.lines:
            flags.append("gold_no_lines")
        for c in sorted(set(corrections)):
            flags.append(f"gold_fix:{c}")
        # Sanity: does the visible PDF show the same invoice as the XML? Some sample
        # PDFs carry an XML that belongs to a different invoice; those gold labels
        # would punish the model for reading the page correctly, so we exclude them.
        # Whitespace is ignored because some PDFs' text layer splits tokens ("4 71102").
        excluded = None
        if gold.invoice_number:
            if gold.invoice_number not in text:
                flags.append("number_split_in_text")
            if _nospace(gold.invoice_number) not in _nospace(text):
                excluded = "xml_number_not_visible"
        if excluded is None and len(text.strip()) < 50:
            excluded = "no_text_layer"

        # Uncorrected gold for the strict score.
        (OUT / "gold_raw" / f"{doc_id}.json").write_text(
            parse_cii(xml, fix=False).model_dump_json(indent=2), encoding="utf-8"
        )
        (OUT / "gold" / f"{doc_id}.json").write_text(
            gold.model_dump_json(indent=2), encoding="utf-8"
        )
        (OUT / "text" / f"{doc_id}.txt").write_text(text, encoding="utf-8")
        manifest.append(
            {
                "id": doc_id,
                "source": path.relative_to(RAW).as_posix(),
                "pdf_sha256": pdf_hash,
                "pages": pages,
                "text_chars": len(text),
                "n_lines": len(gold.lines),
                "flags": flags,
                "excluded": excluded,
                # Same invoice rendered with different layouts shares this key.
                "content_key": content_key(gold),
            }
        )
        if excluded:
            stats[f"excluded:{excluded}"] += 1
            print(f"exclude ({excluded}): {path.relative_to(RAW)}", file=sys.stderr)
        else:
            stats["kept"] += 1
            content_keys.add(manifest[-1]["content_key"])
        for f in flags:
            stats[f"flag:{f}"] += 1

    with (OUT / "manifest.jsonl").open("w", encoding="utf-8") as fh:
        for row in manifest:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    stats["kept_unique_contents"] = len(content_keys)
    for k, v in sorted(stats.items()):
        print(f"{k:28} {v}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
