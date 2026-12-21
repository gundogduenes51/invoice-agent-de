"""Download the public ZUGFeRD sample corpora (all Apache-2.0) into data/raw.

Usage: uv run python scripts/fetch_data.py
"""

from __future__ import annotations

import subprocess
from pathlib import Path

RAW = Path(__file__).resolve().parents[1] / "data" / "raw"

REPOS = {
    "corpus": "https://github.com/ZUGFeRD/corpus.git",
    "b2b": "https://github.com/ZUGFeRD/b2b.git",
    # Only the PDFs of the Mustang test resources (official ZUGFeRD 2.5 examples among them).
    "mustangproject": "https://github.com/ZUGFeRD/mustangproject.git",
}


def git(*args: str, cwd: Path | None = None) -> None:
    subprocess.run(["git", "-c", "core.longpaths=true", *args], cwd=cwd, check=True)


def main() -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    for name, url in REPOS.items():
        target = RAW / name
        if target.exists():
            print(f"exists: {target}")
            continue
        if name == "mustangproject":
            git(
                "clone",
                "--depth",
                "1",
                "--filter=blob:none",
                "--sparse",
                url,
                str(target),
            )
            git("sparse-checkout", "set", "--no-cone", "*.pdf", cwd=target)
        else:
            git("clone", "--depth", "1", url, str(target))


if __name__ == "__main__":
    main()
