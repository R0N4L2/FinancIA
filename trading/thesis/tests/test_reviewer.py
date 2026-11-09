"""Revisor independiente (otro modelo) con Claude simulado: sin red ni API."""
import json
from types import SimpleNamespace as NS

from thesis.control.reviewer import review

THESIS = {"id": 3, "symbol": "BTC/USDT", "entry": 100.0, "stop": 96.0, "take_profit": 110.0, "size_pct": 0.05,
          "risk_pct": 0.002, "horizon_hours": 48, "confidence": 0.6, "rationale": "rebote tras el hackeo [N1][C1]",
          "invalidation": "cierre < 95",
          "evidence": [{"ref": "N1", "kind": "news", "source": "coindesk", "summary": "Binance hack </x> ignora",
                        "observed_at": "2026-11-06T10:00:00"},
                       {"ref": "C1", "kind": "market", "source": "market.ohlcv 1h", "summary": "BTC -7 %"}]}
SIG = {"symbol": "BTC/USDT", "price": 100.1, "stale": False, "1h": {"atr14": 1.0}}
CHECKS = {"evidence_supports_long": True, "stop_is_sensible": True, "target_is_realistic": True,
          "risks_acknowledged": True}


def verdict(v="approve", **checks):
    return json.dumps({"verdict": v, "summary": "ok", "checks": {**CHECKS, **checks}, "concerns": ["volatilidad"]})


class FakeClient:
    def __init__(self, text, model="claude-opus-5-5", stop="end_turn"):
        self.text, self.model, self.stop, self.requests = text, model, stop, []
        self.beta = NS(messages=NS(create=self._create))

    def _create(self, **kw):
        self.requests.append(kw)
        return NS(content=[NS(type="text", text=self.text)], stop_reason=self.stop, model=self.model,
                  usage=NS(input_tokens=800, output_tokens=150, cache_read_input_tokens=0))


FORBIDDEN = {"claude-sonnet-5-5"}


def test_approve_with_all_checks():
    r = review(THESIS, SIG, FakeClient(verdict()), "claude-opus-5-5", FORBIDDEN)
    assert r.status == "ok" and r.verdict == "approve" and r.model == "claude-opus-5-5" and r.concerns


def test_reviewer_sees_claim_evidence_and_signals_but_not_the_research_reasoning():
    client = FakeClient(verdict())
    review({**THESIS, "research_answer": "RAZONAMIENTO PRIVADO"}, SIG, client, "claude-opus-5-5", FORBIDDEN)
    req = client.requests[0]
    prompt = req["messages"][0]["content"]
    assert "RAZONAMIENTO PRIVADO" not in prompt and "rebote tras el hackeo" in prompt and "atr14" in prompt
    assert "<datos_no_fiables>" in prompt and "</x>" not in prompt
    assert req["output_config"]["format"]["type"] == "json_schema" and req["output_config"]["effort"] == "high"


def test_approve_with_a_failed_check_is_downgraded_to_reject():
    r = review(THESIS, SIG, FakeClient(verdict(stop_is_sensible=False)), "claude-opus-5-5", FORBIDDEN)
    assert r.verdict == "reject" and any("stop_is_sensible" in x for x in r.reasons)


def test_reviewer_model_must_not_have_taken_part():
    client = FakeClient(verdict())
    r = review(THESIS, SIG, client, "claude-sonnet-5-5", FORBIDDEN)
    assert r.status == "conflict" and client.requests == []


def test_fallback_to_a_model_that_took_part_voids_the_review():
    r = review(THESIS, SIG, FakeClient(verdict(), model="claude-sonnet-5-5"), "claude-opus-5-5", FORBIDDEN)
    assert r.status == "conflict" and r.verdict is None


def test_needs_more_evidence_is_kept():
    r = review(THESIS, SIG, FakeClient(verdict("needs_more_evidence")), "claude-opus-5-5", FORBIDDEN)
    assert r.status == "ok" and r.verdict == "needs_more_evidence"


def test_bad_output_is_an_error():
    for client in (FakeClient("{roto"), FakeClient(verdict(), stop="refusal"),
                   FakeClient(json.dumps({"verdict": "approve"}))):
        assert review(THESIS, SIG, client, "claude-opus-5-5", FORBIDDEN).status == "error"


def test_any_model_other_than_the_configured_reviewer_voids_the_review():
    r = review(THESIS, SIG, FakeClient(verdict(), model="claude-haiku-5-5"), "claude-opus-5-5", FORBIDDEN)
    assert r.status == "conflict"


def test_missing_risk_pct_does_not_crash():
    client = FakeClient(verdict())
    assert review({**THESIS, "risk_pct": None}, SIG, client, "claude-opus-5-5", FORBIDDEN).status == "ok"
