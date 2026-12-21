"""PDF ingestion: file hash and visible text.

The LLM only ever sees this visible text, never the embedded XML.
"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path

import pdfplumber

# pdfminer is very chatty about malformed fonts in sample PDFs.
logging.getLogger("pdfminer").setLevel(logging.ERROR)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def pdf_text(path: Path) -> tuple[str, int]:
    """Return (text, page_count). Layout mode keeps table columns aligned, which helps line items."""
    pages: list[str] = []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            pages.append(page.extract_text(layout=True) or "")
        count = len(pdf.pages)
    text = "\n\f\n".join(p.rstrip() for p in pages)
    return text, count
