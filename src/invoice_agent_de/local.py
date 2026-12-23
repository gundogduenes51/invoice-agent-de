"""Local extraction through Ollama: no invoice data leaves the machine.

Same instructions and output schema as the Claude extractor. Ollama's docs
recommend repeating the JSON schema in the prompt, so the system prompt is
longer here.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request

from pydantic import ValidationError

from .extract import (
    SYSTEM_PROMPT,
    ExtractedInvoice,
    Extraction,
    Usage,
    page_prompt,
    repair_prompt,
    to_invoice,
)
from .schema import Invoice

URL = "http://localhost:11434/api/chat"
ALIASES = {"granite": "granite4.2:8b", "qwen": "qwen3.5:4b"}

# A bigger context pushes part of the model out of GPU memory, so the large one
# is only used for invoices that do not fit into the small one.
CONTEXTS = (8192, 16384)

# Ollama keeps a safety margin and left 9% of Granite on the CPU, which halved the
# speed. With the small context all layers fit on an 8 GB card (about 7.2 GB in use).
ALL_LAYERS = 99


class ContextTooSmall(Exception):
    pass


def _post(body: dict) -> dict:
    request = urllib.request.Request(
        URL, json.dumps(body).encode(), {"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=900) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        message = exc.read().decode(errors="replace")
        if "context" in message:
            raise ContextTooSmall(message) from exc
        raise RuntimeError(f"Ollama {exc.code}: {message[:300]}") from exc


class OllamaExtractor:
    def __init__(self, model: str, post=_post):
        self.model = ALIASES.get(model, model)
        self.name = self.model.replace(":", "-")  # ":" is not allowed in paths
        self.post = post

    def extract(self, text: str) -> Extraction:
        return self._run(page_prompt(text))

    def repair(self, text: str, previous: Invoice, alarms: list[str]) -> Extraction:
        return self._run(repair_prompt(text, previous, alarms))

    def _run(self, prompt: str) -> Extraction:
        schema = ExtractedInvoice.model_json_schema()
        system = f"{SYSTEM_PROMPT}\n\nAnswer with JSON that follows this schema:\n"
        body = {
            "model": self.model,
            "stream": False,
            "think": False,
            "truncate": False,  # fail instead of silently cutting the invoice
            "format": schema,
            "messages": [
                {"role": "system", "content": system + json.dumps(schema)},
                {"role": "user", "content": prompt},
            ],
        }
        usage = Usage(self.model, 0, 0, 0.0, 0.0)
        for ctx in CONTEXTS:
            options = {"num_ctx": ctx, "temperature": 0}
            if ctx == CONTEXTS[0]:
                options["num_gpu"] = ALL_LAYERS
            try:
                r = self.post({**body, "options": options})
            except ContextTooSmall:
                continue
            usage.input_tokens += r.get("prompt_eval_count", 0)
            usage.output_tokens += r.get("eval_count", 0)
            # Without the time to load the model, which only happens now and then.
            usage.latency_s += (r["total_duration"] - r.get("load_duration", 0)) / 1e9
            if r.get("done_reason") == "length":  # no room left for the answer
                continue
            try:
                raw = ExtractedInvoice.model_validate_json(r["message"]["content"])
            except ValidationError:
                return Extraction(Invoice(), None, usage, error="invalid_json")
            return Extraction(to_invoice(raw), raw, usage)
        return Extraction(Invoice(), None, usage, error="context_too_small")
