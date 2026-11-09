import json
import threading
import time
import urllib.request

import pytest

from trader.ai_filter.client import ask_filter
from trader.ai_filter.service import make_server

SIGNAL = {"pair": "BTC/USDT", "features": {"rsi14": 55}, "btc": {"change_24h_pct": 1.0}}


@pytest.fixture
def server():
    def start(backend):
        srv = make_server(backend, model_name="fake", port=0)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        return srv, f"http://127.0.0.1:{srv.server_address[1]}"
    servers = []
    yield lambda backend: servers.append(start(backend)) or servers[-1][1]
    for srv, _ in servers:
        srv.shutdown()


def test_allow_vote_is_positive(server):
    url = server(lambda sig: '{"allow": true, "confidence": 0.8}')
    vote = ask_filter(url, SIGNAL, timeout_s=2)
    assert vote.source == "local_filter" and vote.score == pytest.approx(0.8)


def test_block_vote_is_negative(server):
    url = server(lambda sig: '{"allow": false, "confidence": 0.6}')
    assert ask_filter(url, SIGNAL, timeout_s=2).score == pytest.approx(-0.6)


def test_unparseable_answer_gives_no_vote(server):
    url = server(lambda sig: "no sé")
    assert ask_filter(url, SIGNAL, timeout_s=2) is None


def test_slow_model_gives_no_vote(server):
    url = server(lambda sig: time.sleep(1.5) or '{"allow": true, "confidence": 1}')
    assert ask_filter(url, SIGNAL, timeout_s=0.5) is None


def test_service_down_gives_no_vote():
    assert ask_filter("http://127.0.0.1:9", SIGNAL, timeout_s=0.5) is None


def test_service_reports_latency_and_rejects_bad_input(server):
    url = server(lambda sig: '{"allow": true, "confidence": 0.5}')
    body = json.loads(urllib.request.urlopen(urllib.request.Request(
        url + "/decide", data=json.dumps(SIGNAL).encode(), method="POST"), timeout=2).read())
    assert body["model"] == "fake" and body["latency_ms"] >= 0 and body["allow"] is True
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(urllib.request.Request(url + "/decide", data=b"[1,2]", method="POST"), timeout=2)
    assert e.value.code == 400


def test_bad_content_length_gets_400(server):
    import http.client
    url = server(lambda sig: '{"allow": true, "confidence": 0.5}')
    host, port = url.removeprefix("http://").split(":")
    conn = http.client.HTTPConnection(host, int(port), timeout=2)
    conn.putrequest("POST", "/decide")
    conn.putheader("Content-Length", "abc")
    conn.endheaders()
    assert conn.getresponse().status == 400
