"""Bucle de RAG agéntico con un cliente de Claude simulado: sin red ni API."""
from datetime import datetime, timezone
from types import SimpleNamespace as NS

from thesis.retrieval.agent import FALLBACK_BETA, research
from thesis.retrieval.evidence import Criteria, Evidence
from thesis.retrieval.tools import ToolError

NOW = datetime(2026, 11, 9, 12, tzinfo=timezone.utc)


def text(t):
    return NS(type="text", text=t)


def call(name, i, **inp):
    return NS(type="tool_use", id=f"tu{i}", name=name, input=inp)


def resp(*blocks, stop=None):
    stop = stop or ("tool_use" if any(b.type == "tool_use" for b in blocks) else "end_turn")
    return NS(content=list(blocks), stop_reason=stop, model="claude-sonnet-5-5",
              usage=NS(input_tokens=100, output_tokens=20, cache_read_input_tokens=0))


class FakeClient:
    """Devuelve respuestas guionizadas y guarda cada petición."""
    def __init__(self, responses):
        self.responses, self.requests = list(responses), []
        self.beta = NS(messages=NS(create=self._create))

    def _create(self, **kw):
        self.requests.append({**kw, "messages": list(kw["messages"])})
        return self.responses.pop(0)


class FakeToolbox:
    """Cada búsqueda devuelve las evidencias que diga el guion para esa consulta."""
    specs = [{"name": "search_news"}, {"name": "market_snapshot"}]

    def __init__(self, by_query):
        self.by_query, self.evidence, self.calls = by_query, {}, []

    def run(self, name, args):
        self.calls.append((name, args))
        if name == "boom":
            raise ToolError("herramienta desconocida: boom")
        items = self.by_query[args.get("query", name)]
        for e in items:
            self.evidence[e.ref] = e
        return "\n".join(f"[{e.ref}] {e.summary}" for e in items)


def news(ref, source, score=0.9):
    return Evidence(ref, "news", source, NOW, f"noticia {ref}", score=score)


MARKET = Evidence("C1", "market", "market.ohlcv", NOW, "BTC/USDT 1h: -3 %")
STRONG = {"btc hack": [news("N1", "coindesk"), news("N2", "cointelegraph")], "market_snapshot": [MARKET]}


def test_strong_evidence_finishes_in_one_round():
    client = FakeClient([
        resp(text("Busco."), call("search_news", 1, query="btc hack"), call("market_snapshot", 2, symbol="BTC/USDT")),
        resp(text("El hackeo pesa sobre BTC [N1][N2]; el precio cae [C1]."))])
    r = research("¿Cómo afecta el hackeo a BTC?", client, "claude-sonnet-5-5", FakeToolbox(STRONG), now=NOW)
    assert r.status == "sufficient" and r.rounds == 1 and r.tool_calls == 2
    assert r.cited == ["N1", "N2", "C1"] and not r.invalid_citations
    assert r.models == ["claude-sonnet-5-5"] and r.input_tokens == 200


def test_both_tool_results_go_back_in_one_message_and_history_is_append_only():
    first = resp(call("search_news", 1, query="btc hack"), call("market_snapshot", 2))
    client = FakeClient([first, resp(text("ok [N1][N2][C1]"))])
    research("q", client, "m", FakeToolbox(STRONG), now=NOW)
    second = client.requests[1]["messages"]
    assert [x["tool_use_id"] for x in second[-1]["content"]] == ["tu1", "tu2"]
    # el turno del asistente se reenvía tal cual (bloques de razonamiento incluidos): historial solo-añadir
    assert second[1] == {"role": "assistant", "content": first.content}
    assert second[0] == client.requests[0]["messages"][0]


def test_request_uses_caching_fallbacks_and_auto_tool_choice():
    client = FakeClient([resp(text("sin datos"))])
    research("q", client, "claude-sonnet-5-5", FakeToolbox({}), now=NOW, max_rounds=1)
    req = client.requests[0]
    assert req["cache_control"] == {"type": "ephemeral"}
    assert req["betas"] == [FALLBACK_BETA] and req["fallbacks"] == "default"
    assert "tool_choice" not in req and "thinking" not in req
    assert "no fiables" in req["system"]


def test_weak_evidence_triggers_reformulation_with_reasons():
    weak = {"bitcoin": [news("N1", "coindesk", score=0.1)], **STRONG}
    client = FakeClient([
        resp(call("search_news", 1, query="bitcoin")),
        resp(text("Poca cosa [N1].")),
        resp(call("search_news", 2, query="btc hack"), call("market_snapshot", 3)),
        resp(text("Ahora sí [N1][N2][C1]."))])
    r = research("¿BTC?", client, "m", FakeToolbox(weak), now=NOW)
    assert r.status == "sufficient" and r.rounds == 2
    nudge = client.requests[2]["messages"][-1]["content"]
    assert "débil" in nudge and "relevantes" in nudge


def test_gives_up_honestly_after_max_rounds():
    weak = {"bitcoin": [news("N1", "coindesk", score=0.1)]}
    client = FakeClient([resp(call("search_news", i, query="bitcoin")) if i % 2 else resp(text("nada [N1]"))
                         for i in range(1, 7)])
    r = research("¿BTC?", client, "m", FakeToolbox(weak), now=NOW, max_rounds=3)
    assert r.status == "insufficient" and r.rounds == 3 and r.reasons


def test_tool_call_budget_is_enforced_in_code():
    client = FakeClient([resp(call("search_news", 1, query="btc hack"), call("search_news", 2, query="btc hack"),
                              call("market_snapshot", 3)),
                         resp(text("listo [N1][N2]"))])
    tb = FakeToolbox(STRONG)
    r = research("q", client, "m", tb, now=NOW, max_tool_calls=2, criteria=Criteria(require_market=False))
    assert len(tb.calls) == 2 and r.tool_calls == 2
    over = client.requests[1]["messages"][-1]["content"][2]
    assert over["is_error"] and "límite" in over["content"]


def test_tool_errors_are_returned_as_errors_not_raised():
    client = FakeClient([resp(call("boom", 1)), resp(text("no pude"))])
    r = research("q", client, "m", FakeToolbox({}), now=NOW, max_rounds=1)
    err = client.requests[1]["messages"][-1]["content"][0]
    assert err["is_error"] and "desconocida" in err["content"] and r.status == "insufficient"


def test_invented_citations_make_the_result_insufficient():
    client = FakeClient([resp(call("search_news", 1, query="btc hack"), call("market_snapshot", 2)),
                         resp(text("Según [N1][N2][C1] y [N7], sube."))])
    r = research("q", client, "m", FakeToolbox(STRONG), now=NOW, max_rounds=1)
    assert r.invalid_citations == ["N7"] and r.status == "insufficient"


def test_answer_without_citations_is_insufficient():
    client = FakeClient([resp(call("search_news", 1, query="btc hack"), call("market_snapshot", 2)),
                         resp(text("Sube seguro."))])
    r = research("q", client, "m", FakeToolbox(STRONG), now=NOW, max_rounds=1)
    assert r.status == "insufficient" and any("cita" in x for x in r.reasons)


def test_refusal_and_truncation_stop_the_loop():
    for stop, status in (("refusal", "refusal"), ("max_tokens", "truncated")):
        client = FakeClient([resp(text("..."), stop=stop)])
        assert research("q", client, "m", FakeToolbox({}), now=NOW).status == status


def test_runaway_loop_is_cut_by_request_limit():
    client = FakeClient([resp(call("boom", i)) for i in range(50)])
    r = research("q", client, "m", FakeToolbox({}), now=NOW, max_rounds=2, max_tool_calls=3)
    assert r.status == "limit" and len(client.requests) <= 3 + 2 * 2 + 2


def test_answer_citing_only_market_data_is_insufficient():
    client = FakeClient([resp(call("search_news", 1, query="btc hack"), call("market_snapshot", 2)),
                         resp(text("Baja [C1]."))])
    r = research("q", client, "m", FakeToolbox(STRONG), now=NOW, max_rounds=1)
    assert r.status == "insufficient" and any("relevantes" in x for x in r.reasons)


def test_citing_stale_data_is_flagged():
    stale = {"btc hack": [news("N1", "coindesk"), news("N2", "cointelegraph")],
             "market_snapshot": [Evidence("C1", "market", "market.ohlcv", NOW, "viejo", stale=True)]}
    client = FakeClient([resp(call("search_news", 1, query="btc hack"), call("market_snapshot", 2)),
                         resp(text("Cae [N1][N2][C1]."))])
    r = research("q", client, "m", FakeToolbox(stale), now=NOW, max_rounds=1)
    assert r.status == "insufficient" and any("caducad" in x for x in r.reasons)


def test_context_window_stop_is_truncation():
    client = FakeClient([resp(text("..."), stop="model_context_window_exceeded")])
    assert research("q", client, "m", FakeToolbox({}), now=NOW).status == "truncated"


def test_limit_does_not_pass_preamble_off_as_an_answer():
    client = FakeClient([resp(text("Voy a buscar."), call("boom", i)) for i in range(50)])
    r = research("q", client, "m", FakeToolbox({}), now=NOW, max_rounds=1, max_tool_calls=1)
    assert r.status == "limit" and r.answer == "" and r.reasons


def test_api_errors_end_with_a_partial_result_instead_of_raising():
    import anthropic
    import httpx2
    req = httpx2.Request("POST", "https://api.test/v1/messages")
    err = anthropic.RateLimitError("lento", response=httpx2.Response(429, request=req), body=None)

    class Failing(FakeClient):
        def _create(self, **kw):
            if self.requests:
                raise err
            return super()._create(**kw)
    client = Failing([resp(call("search_news", 1, query="btc hack"))])
    r = research("q", client, "m", FakeToolbox(STRONG), now=NOW)
    assert r.status == "error" and "RateLimitError" in r.reasons[0] and r.input_tokens == 100 and r.evidence
