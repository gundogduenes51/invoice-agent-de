import json

import pytest

from invoice_agent_de.runner import load_manifest


def test_duplicate_ids_are_rejected(tmp_path):
    rows = [{"id": "a", "excluded": None}, {"id": "a", "excluded": None}]
    (tmp_path / "manifest.jsonl").write_text(
        "\n".join(json.dumps(r) for r in rows), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="duplicate ids"):
        load_manifest(tmp_path)
