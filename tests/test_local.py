"""Ollama extractor with a fake server: no model needed."""

import json
from decimal import Decimal

from invoice_agent_de.extract import ExtractedInvoice
from invoice_agent_de.local import ContextTooSmall, OllamaExtractor

EMPTY = dict.fromkeys(ExtractedInvoice.model_fields) | {"lines": []}


def answer(content: str, done_reason: str = "stop") -> dict:
    return {
        "message": {"content": content},
        "done_reason": done_reason,
        "prompt_eval_count": 100,
        "eval_count": 50,
        "total_duration": 5_000_000_000,
        "load_duration": 3_000_000_000,
    }


class FakeServer:
    def __init__(self, *results):
        self.results = list(results)
        self.contexts: list[int] = []

    def __call__(self, body):
        self.contexts.append(body["options"]["num_ctx"])
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


GOOD = answer(json.dumps(EMPTY | {"net_total": "1.234,50"}))


def test_answer_is_parsed_and_load_time_is_not_counted():
    ex = OllamaExtractor("granite", post=FakeServer(GOOD)).extract("Rechnung")
    assert ex.invoice.net_total == Decimal("1234.50")
    assert (ex.usage.latency_s, ex.usage.cost_usd, ex.error) == (2.0, 0.0, None)


def test_long_invoice_uses_the_large_context():
    server = FakeServer(ContextTooSmall("too long"), GOOD)
    ex = OllamaExtractor("granite", post=server).extract("Rechnung")
    assert ex.error is None and server.contexts == [8192, 16384]


def test_cut_answer_is_tried_again_and_both_calls_count():
    server = FakeServer(answer('{"net_', "length"), GOOD)
    ex = OllamaExtractor("granite", post=server).extract("Rechnung")
    assert ex.error is None and ex.usage.latency_s == 4.0


def test_failures_are_reported():
    bad = OllamaExtractor("qwen", post=FakeServer(answer("no json")))
    assert bad.extract("x").error == "invalid_json"
    full = FakeServer(ContextTooSmall(""), ContextTooSmall(""))
    assert OllamaExtractor("qwen", post=full).extract("x").error == "context_too_small"
