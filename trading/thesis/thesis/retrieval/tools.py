"""Herramientas de solo lectura del RAG agéntico: noticias (txtai), contexto macro (intel) y velas (market).

Ninguna herramienta escribe ni opera. Los argumentos se validan en código además del esquema estricto, y el texto
de las noticias se entrega marcado como dato no fiable: nunca son instrucciones.
"""
import re
from datetime import datetime, timedelta, timezone
from statistics import fmean

from ..ingest.normalize import Observation, is_stale
from .evidence import Evidence

CATEGORIES = ["crypto", "central_bank", "finance", "energy", "geopolitics", "government"]
MACRO_GROUPS = ["macro", "rates", "liquidity", "cb", "crypto", "market"]
TIMEFRAMES = {"30m": timedelta(minutes=30), "1h": timedelta(hours=1), "4h": timedelta(hours=4),
              "1d": timedelta(days=1)}
_SYMBOL = re.compile(r"[A-Z0-9]{2,10}/[A-Z]{3,5}")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
_IDENT = re.compile(r"^[a-z_][a-z0-9_]*$")
SNIPPET = 300


class ToolError(Exception):
    """Llamada inválida o sin datos: vuelve al modelo como tool_result con is_error."""


def _spec(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {"name": name, "description": description, "strict": True,
            "input_schema": {"type": "object", "properties": properties, "required": required,
                             "additionalProperties": False}}


TOOL_SPECS = [
    _spec("search_news",
          "Búsqueda híbrida (semántica + palabras clave) en noticias recientes de cripto, bancos centrales, "
          "finanzas, energía, geopolítica y gobierno. Las consultas funcionan mejor en inglés. Devuelve titulares "
          "con fecha, fuente y referencia [N#].",
          {"query": {"type": "string", "description": "Consulta concreta, p. ej. 'Binance hack outflows'"},
           "k": {"type": "integer", "description": "Resultados, 1-10 (por defecto 6)"},
           "category": {"type": "string", "enum": CATEGORIES},
           "since_days": {"type": "integer", "description": "Solo noticias de los últimos N días (1-90)"}},
          ["query"]),
    _spec("macro_snapshot",
          "Último valor de series macro con su fecha real: macro (VIX, DXY…), rates (curva de tipos), liquidity "
          "(liquidez neta de la Fed), cb (tipos oficiales de bancos centrales), crypto (precios, dominancia), "
          "market (índices). Las series caducadas se marcan CADUCADO. Referencia [M#].",
          {"group": {"type": "string", "enum": MACRO_GROUPS}}, ["group"]),
    _spec("market_snapshot",
          "Resumen técnico de las últimas velas de un par (cierre, variación, máximos/mínimos, SMA20/50, ATR14, "
          "volumen). Referencia [C#].",
          {"symbol": {"type": "string", "description": "Par, p. ej. BTC/USDT"},
           "timeframe": {"type": "string", "enum": list(TIMEFRAMES)},
           "bars": {"type": "integer", "description": "Velas a resumir, 20-500 (por defecto 100)"}},
          ["symbol", "timeframe"]),
]


def _int(args: dict, key: str, default: int, low: int, high: int) -> int:
    value = args.get(key, default)
    if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
        raise ToolError(f"{key} debe ser un entero entre {low} y {high}")
    return value


def _choice(args: dict, key: str, options, required: bool = True):
    value = args.get(key)
    if value is None and not required:
        return None
    if value not in options:
        raise ToolError(f"{key} debe ser uno de: {', '.join(options)}")
    return value


def _date(value) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str) and value:
        return _date(datetime.fromisoformat(value))
    return None


def _safe(text) -> str:
    """Texto de terceros: sin caracteres de control y sin < > con los que cerrar el envoltorio de datos."""
    return _CONTROL.sub("", str(text or "")).replace("<", "‹").replace(">", "›")


def _sma(values: list[float], n: int) -> float | None:
    return fmean(values[-n:]) if len(values) >= n else None


class Toolbox:
    specs = TOOL_SPECS

    def __init__(self, conn, index, now: datetime | None = None, intel_schema: str = "intel",
                 market_schema: str = "market"):
        for s in (intel_schema, market_schema):
            if not _IDENT.fullmatch(s):
                raise ValueError(f"esquema no válido: {s}")
        self.conn, self.index = conn, index
        self.now = now or datetime.now(timezone.utc)
        self.intel, self.market = intel_schema, market_schema
        self.evidence: dict[str, Evidence] = {}
        self._counts = {"N": 0, "M": 0, "C": 0}
        self._by_link: dict[str, str] = {}   # la misma noticia encontrada dos veces conserva su referencia

    def _add(self, prefix: str, **fields) -> Evidence:
        link = fields.get("link")
        if link and link in self._by_link:
            return self.evidence[self._by_link[link]]
        self._counts[prefix] += 1
        e = Evidence(f"{prefix}{self._counts[prefix]}", **fields)
        self.evidence[e.ref] = e
        if link:
            self._by_link[link] = e.ref
        return e

    def run(self, name: str, args: dict) -> str:
        handler = {"search_news": self._news, "macro_snapshot": self._macro,
                   "market_snapshot": self._market}.get(name)
        if handler is None:
            raise ToolError(f"herramienta desconocida: {name}")
        return handler(args if isinstance(args, dict) else {})

    def _news(self, args: dict) -> str:
        query = args.get("query")
        if not isinstance(query, str) or not query.strip() or len(query) > 300:
            raise ToolError("query debe ser un texto de 1 a 300 caracteres")
        k = _int(args, "k", 6, 1, 10)
        category = _choice(args, "category", CATEGORIES, required=False)
        since = None
        if args.get("since_days") is not None:
            since = (self.now - timedelta(days=_int(args, "since_days", 7, 1, 90))).date().isoformat()
        hits = self.index.search(query.strip(), k=k, category=category, since=since)
        if not hits:
            return "Sin resultados. Prueba otra formulación (en inglés), otra categoría o un periodo más amplio."
        parsed = []   # se valida todo antes de registrar nada: el modelo nunca cita lo que no vio
        try:
            for h in hits:
                parsed.append((h, _date(h.get("published_at")), round(float(h["score"]), 3)))
        except (KeyError, TypeError, ValueError) as e:
            raise ToolError(f"resultado de búsqueda mal formado ({type(e).__name__})") from None
        lines = []
        for h, published, score in parsed:
            e = self._add("N", kind="news", source=_safe(h.get("source")), observed_at=published,
                          summary=_safe(h.get("title")), score=score, link=h.get("link"))
            when = published.strftime("%Y-%m-%d %H:%M") if published else "sin fecha"
            lines.append(f"[{e.ref}] {when} · {e.source} · {_safe(h.get('category'))} · relevancia {e.score}\n"
                         f"{e.summary}\n{_safe((h.get('text') or '')[:SNIPPET])}")
        return "<datos_no_fiables>\n" + "\n\n".join(lines) + "\n</datos_no_fiables>"

    def _macro(self, args: dict) -> str:
        group = _choice(args, "group", MACRO_GROUPS)
        with self.conn.cursor() as cur:
            cur.execute(f"SELECT series, observed_at, value, unit, source FROM {self.intel}.latest "
                        "WHERE series LIKE %s ORDER BY series LIMIT 40", (group + ".%",))
            rows = cur.fetchall()
        if not rows:
            raise ToolError(f"no hay series del grupo {group}; ¿se ha ejecutado thesis ingest?")
        flags = [is_stale(Observation(*r), self.now) for r in rows]
        lines = [f"{_safe(series)} = {value:g} {_safe(unit)} ({observed:%Y-%m-%d}){' CADUCADO' if stale else ''}"
                 for (series, observed, value, unit, _), stale in zip(rows, flags)]
        # el grupo solo cuenta como evidencia si al menos una serie está al día
        e = self._add("M", kind="macro", source=f"intel.{group}", observed_at=max(r[1] for r in rows),
                      summary="; ".join(lines[:5]) + ("…" if len(lines) > 5 else ""), stale=all(flags))
        return (f"[{e.ref}] Grupo {group}{' (todo CADUCADO: no es un dato actual)' if e.stale else ''}\n"
                "<datos_no_fiables>\n" + "\n".join(lines) + "\n</datos_no_fiables>")

    def _market(self, args: dict) -> str:
        symbol = args.get("symbol")
        if not isinstance(symbol, str) or not _SYMBOL.fullmatch(symbol):
            raise ToolError("symbol debe tener el formato BASE/COTIZADA, p. ej. BTC/USDT")
        timeframe = _choice(args, "timeframe", list(TIMEFRAMES))
        bars = _int(args, "bars", 100, 20, 500)
        tf = TIMEFRAMES[timeframe]
        with self.conn.cursor() as cur:   # solo velas cerradas: la que está en curso tiene volumen y cierre parciales
            cur.execute(f"SELECT ts, open, high, low, close, volume FROM {self.market}.ohlcv "
                        "WHERE symbol = %s AND timeframe = %s AND ts <= %s ORDER BY ts DESC LIMIT %s",
                        (symbol, timeframe, self.now - tf, bars))
            rows = cur.fetchall()[::-1]
        if len(rows) < 20:
            raise ToolError(f"no hay velas suficientes de {symbol} {timeframe}")
        closes = [r[4] for r in rows]
        last_ts = rows[-1][0]
        stale = self.now - (last_ts + tf) > tf + timedelta(hours=1)   # falta más de una vela (+1 h de margen)
        trs = [max(h - lo, abs(h - pc), abs(lo - pc)) for (_, _, h, lo, _, _), pc in zip(rows[1:], closes)]
        atr = fmean(trs[-14:])
        sma20, sma50 = _sma(closes, 20), _sma(closes, 50)
        vol_ratio = rows[-1][5] / fmean(r[5] for r in rows[-20:]) if fmean(r[5] for r in rows[-20:]) else 0
        last = closes[-1]
        summary = (f"{symbol} {timeframe}: cierre {last:g}, {(last / closes[0] - 1):+.2%} en {len(rows)} velas")
        e = self._add("C", kind="market", source=f"market.ohlcv {timeframe}", observed_at=last_ts,
                      summary=summary, stale=stale)
        lines = [f"[{e.ref}] {summary}{' — CADUCADO: la última vela es de ' + f'{last_ts:%Y-%m-%d %H:%M}' if stale else ''}",
                 f"última vela {last_ts:%Y-%m-%d %H:%M %Z}",
                 f"máximo {max(r[2] for r in rows):g} · mínimo {min(r[3] for r in rows):g}",
                 f"SMA20 {sma20:g} (precio {'por encima' if last > sma20 else 'por debajo'})",
                 f"SMA50 {sma50:g}" if sma50 else "SMA50 n/d (pocas velas)",
                 f"ATR14 (media simple) {atr:g} ({atr / last:.2%} del precio)",
                 f"volumen de la última vela: {vol_ratio:.2f}× la media de 20"]
        return "\n".join(lines)
