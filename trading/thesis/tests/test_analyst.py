"""Analista: tesis estructurada a partir de investigación + señales, con Claude simulado (sin red ni API)."""
import json
from types import SimpleNamespace as NS

import anthropic
import httpx2

from thesis.decision.analyst import Limits, decide
from thesis.retrieval.agent import FALLBACK_BETA, ResearchResult

SIG = {"symbol": "BTC/USDT", "price": 100.0, "price_at": "2026-11-09T11:00:00+00:00", "stale": False,
       "trend_1d": "bajista", "1h": {"atr14": 1.0, "rsi14": 35.0}, "4h": {"low20": 95.0}}
LIMITS = Limits(max_position_pct=0.10, max_risk_pct=0.01, ttl_hours=2)
EVIDENCE = [{"ref": "N1", "kind": "news", "source": "coindesk", "summary": "Binance hack", "stale": False},
            {"ref": "C1", "kind": "market", "source": "market.ohlcv 1h", "summary": "BTC -7 %", "stale": False},
            {"ref": "M1", "kind": "macro", "source": "intel.cb", "summary": "viejo", "stale": True}]


def research(status="sufficient", cited=("N1", "C1")):
    return ResearchResult("¿BTC?", "BTC cae por el hackeo [N1][C1].", status, evidence=EVIDENCE, cited=list(cited))


def answer(**over):
    base = {"decision": "propose", "entry": 100.0, "stop": 96.0, "take_profit": 110.0, "size_pct": 0.05,
            "horizon_hours": 48, "confidence": 0.6, "rationale": "rebote técnico [C1]", "invalidation": "cierre < 95",
            "evidence_refs": ["N1", "C1"]}
    return json.dumps({**base, **over})


class FakeClient:
    def __init__(self, text, stop="end_turn"):
        self.text, self.stop, self.requests = text, stop, []
        self.beta = NS(messages=NS(create=self._create))

    def _create(self, **kw):
        self.requests.append(kw)
        return NS(content=[NS(type="text", text=self.text)], stop_reason=self.stop, model="claude-sonnet-5-5",
                  usage=NS(input_tokens=500, output_tokens=120, cache_read_input_tokens=0))


def test_valid_answer_becomes_a_draft_with_cited_evidence():
    client = FakeClient(answer())
    d = decide(research(), SIG, client, "claude-sonnet-5-5", LIMITS)
    assert d.status == "draft" and d.proposal.symbol == "BTC/USDT" and d.proposal.size_pct == 0.05
    assert d.model == "claude-sonnet-5-5" and d.input_tokens == 500


def test_request_asks_for_json_schema_and_shows_signals_limits_and_untrusted_research():
    client = FakeClient(answer())
    decide(research(), SIG, client, "m", LIMITS)
    req = client.requests[0]
    assert req["output_config"]["format"]["type"] == "json_schema"
    assert req["betas"] == [FALLBACK_BETA] and req["fallbacks"] == "default" and "tools" not in req
    prompt = req["messages"][0]["content"]
    assert "<datos_no_fiables>" in prompt and "BTC cae" in prompt and "atr14" in prompt and "10%" in prompt
    assert "solo compra" in req["system"].lower() or "spot" in req["system"].lower()


def test_insufficient_research_never_reaches_the_model():
    client = FakeClient(answer())
    d = decide(research(status="insufficient"), SIG, client, "m", LIMITS)
    assert d.status == "skipped" and client.requests == []


def test_no_trade_is_a_valid_outcome():
    d = decide(research(), SIG, FakeClient(answer(decision="no_trade", rationale="sin ventaja")), "m", LIMITS)
    assert d.status == "no_trade" and d.proposal is None and "sin ventaja" in d.reasons[0]


def test_limits_resize_the_model_proposal():
    d = decide(research(), SIG, FakeClient(answer(stop=88.0, size_pct=0.10, take_profit=130.0)), "m", LIMITS)
    assert d.status == "draft" and abs(d.proposal.size_pct - 0.01 / 0.12) < 1e-9 and d.notes


def test_refs_outside_the_research_or_stale_are_rejected():
    for refs in (["N9"], ["M1"], ["C1", "N2"]):
        d = decide(research(), SIG, FakeClient(answer(evidence_refs=refs)), "m", LIMITS)
        assert d.status == "rejected" and any("evidencia" in r for r in d.reasons), refs


def test_broken_json_or_truncation_is_an_error_not_a_crash():
    assert decide(research(), SIG, FakeClient("{no es json"), "m", LIMITS).status == "error"
    assert decide(research(), SIG, FakeClient(answer(), stop="max_tokens"), "m", LIMITS).status == "error"
    assert decide(research(), SIG, FakeClient(answer(), stop="refusal"), "m", LIMITS).status == "error"
    assert decide(research(), SIG, FakeClient(json.dumps({"decision": "propose"})), "m", LIMITS).status == "error"


def test_api_error_is_reported():
    req = httpx2.Request("POST", "https://api.test/v1/messages")

    class Failing(FakeClient):
        def _create(self, **kw):
            raise anthropic.InternalServerError("caído", response=httpx2.Response(500, request=req), body=None)
    d = decide(research(), SIG, Failing(""), "m", LIMITS)
    assert d.status == "error" and "InternalServerError" in d.reasons[0]


def test_absurdly_large_numbers_are_an_error_not_a_crash():
    text = answer().replace('"entry": 100.0', '"entry": 1' + "0" * 400)
    assert decide(research(), SIG, FakeClient(text), "m", LIMITS).status == "error"
