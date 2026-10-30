"""Cliente del filtro local, usado por la estrategia. Cualquier fallo devuelve None (= sin voto = no se opera)."""
import json
import urllib.request

from ..consensus import Vote


def ask_filter(url: str, signal: dict, timeout_s: float) -> Vote | None:
    req = urllib.request.Request(url.rstrip("/") + "/decide", data=json.dumps(signal).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            body = json.loads(resp.read())
        allow, conf = body["allow"], float(body["confidence"])
    except Exception:
        return None
    if not isinstance(allow, bool):
        return None
    return Vote("local_filter", conf if allow else -conf, f"{body.get('model', '?')} {body.get('latency_ms', '?')}ms")
