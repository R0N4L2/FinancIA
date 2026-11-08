"""Informe semanal del A/B (bot sin IA vs bot con IA), en Markdown, en user_data/reports/.

Además de las operaciones cerradas, evalúa cada decisión del bot con IA aunque no llegue a comprar:
compara el rendimiento a 24h de las señales que dejó pasar con el de las que bloqueó (evaluación en sombra).
Con pocas operaciones al mes, es la forma de saber antes si el filtro aporta.

Uso: uv run python -m trader.report            (lo lanza el planificador los domingos a las 23:30 UTC)
"""
import math
import re
from datetime import datetime, timedelta, timezone

from .db import ROOT, connect
from .jobs import SYMBOLS

AB_START = datetime(2026, 11, 8, 3, 27, tzinfo=timezone.utc)   # arranque del bot con IA (DECISIONES.md)
REPORTS = ROOT / "user_data" / "reports"
BOTS = ("bot_baseline", "bot_ai")                                # esquemas fijos, nunca vienen del usuario
_VOTE = re.compile(r"([a-z_:]+)=([+-]\d+(?:\.\d+)?)")


def bot_stats(closed: list[tuple[float, float]], open_count: int) -> dict:
    """closed: [(beneficio en USDT, beneficio relativo), ...] en orden de cierre."""
    pnl = [p for p, _ in closed]
    gains, losses = sum(p for p in pnl if p > 0), -sum(p for p in pnl if p < 0)
    cum = peak = dd = 0.0
    for p in pnl:
        cum += p
        peak = max(peak, cum)
        dd = max(dd, peak - cum)
    return {
        "closed": len(pnl), "open": open_count, "pnl_usdt": round(sum(pnl), 2),
        "win_rate_pct": round(sum(p > 0 for p in pnl) / len(pnl) * 100, 1) if pnl else None,
        "profit_factor": (gains / losses if losses else math.inf) if pnl else None,
        "max_drawdown_usdt": round(dd, 2),
    }


def parse_votes(reason: str) -> dict[str, float]:
    tail = reason.split(" | ", 1)[1] if " | " in reason else ""
    return {src: float(v) for src, v in _VOTE.findall(tail)}


def shadow_summary(rows: list[tuple[bool, float | None]]) -> dict:
    """rows: [(se dejó pasar, rendimiento del par 24h después o None si aún no se conoce)]."""
    known = [(a, r) for a, r in rows if r is not None]
    mean = lambda xs: round(sum(xs) / len(xs) * 100, 3) if xs else None  # noqa: E731
    return {
        "allowed": sum(a for a, _ in rows), "blocked": sum(not a for a, _ in rows),
        "pending": len(rows) - len(known),
        "allowed_mean_pct": mean([r for a, r in known if a]),
        "blocked_mean_pct": mean([r for a, r in known if not a]),
    }


def _fmt(v, suffix: str = "") -> str:
    if v is None:
        return "—"
    if isinstance(v, float) and math.isinf(v):
        return "∞"
    return f"{v:.2f}{suffix}" if isinstance(v, float) else f"{v}{suffix}"


def render(d: dict) -> str:
    lines = [f"# Informe semanal · {d['since']} → {d['until']}", "",
             f"A/B en dry-run desde {d['ab_start']}. Cifras acumuladas desde el inicio del A/B.", "",
             "## Bots", "", "| Bot | Cerradas | Abiertas | Resultado (USDT) | Aciertos | Profit factor | Caída máx. (USDT) |",
             "|---|---|---|---|---|---|---|"]
    for bot, s in d["bots"].items():
        lines.append(f"| `{bot}` | {s['closed']} | {s['open']} | {_fmt(s['pnl_usdt'])} | {_fmt(s['win_rate_pct'], '%')} "
                     f"| {_fmt(s['profit_factor'])} | {_fmt(s['max_drawdown_usdt'])} |")
    sh = d["shadow"]
    lines += ["", "## Decisiones del bot con IA (evaluación en sombra)", "",
              "Rendimiento del par 24h después de cada decisión, haya comprado o no.", "",
              "| | Decisiones | Rendimiento medio a 24h |", "|---|---|---|",
              f"| Dejó pasar | {sh['allowed']} | {_fmt(sh['allowed_mean_pct'], '%')} |",
              f"| Bloqueó | {sh['blocked']} | {_fmt(sh['blocked_mean_pct'], '%')} |",
              "", f"Pendientes de resultado (menos de 24h): {sh['pending']}.", ""]
    if d["votes"]:
        lines += ["## Votos medios por fuente", "", "| Fuente | Voto medio | Votos |", "|---|---|---|"]
        lines += [f"| `{src}` | {mean:+.2f} | {n} |" for src, (mean, n) in sorted(d["votes"].items())]
        lines.append("")
    lines += ["## Mercado y riesgo", "", "| | Valor |", "|---|---|"]
    lines += [f"| Cambio {k} | {_fmt(v, '%')} |" for k, v in d["market"].items()]
    lines += [f"| {k} | {_fmt(v, '%')} |" for k, v in d["risk"].items()]
    lines += ["", "Regla del A/B (fijada antes de empezar): si el bot con IA no mejora al bot sin IA en resultado "
              "**y** caída máxima tras 4 semanas, el filtro se desactiva (DECISIONES.md). Con pocas operaciones, "
              "la evaluación en sombra es la señal más temprana.", ""]
    return "\n".join(lines)


def collect(conn, until: datetime) -> dict:
    with conn.cursor() as cur:
        bots = {}
        for bot in BOTS:
            cur.execute("SELECT to_regclass(%s)", (f"{bot}.trades",))
            if cur.fetchone()[0] is None:
                bots[bot] = bot_stats([], 0)
                continue
            cur.execute(f"SELECT close_profit_abs, close_profit FROM {bot}.trades WHERE NOT is_open "
                        f"AND open_date >= %s ORDER BY close_date", (AB_START,))
            closed = [(float(a or 0), float(r or 0)) for a, r in cur.fetchall()]
            cur.execute(f"SELECT count(*) FROM {bot}.trades WHERE is_open")
            bots[bot] = bot_stats(closed, cur.fetchone()[0])
        cur.execute("""
            SELECT d.allowed, f.close / c.close - 1, d.reason FROM model.ai_decisions d
            LEFT JOIN LATERAL (SELECT close FROM market.ohlcv WHERE symbol = d.symbol AND timeframe = '1h'
                               AND ts <= d.ts ORDER BY ts DESC LIMIT 1) c ON true
            LEFT JOIN LATERAL (SELECT close FROM market.ohlcv WHERE symbol = d.symbol AND timeframe = '1h'
                               AND ts >= d.ts + interval '24 hours' ORDER BY ts LIMIT 1) f ON true
            WHERE d.bot = 'bot_ai' AND d.ts >= %s""", (AB_START,))
        decisions = cur.fetchall()
        votes: dict[str, list[float]] = {}
        for _, _, reason in decisions:
            for src, v in parse_votes(reason or "").items():
                votes.setdefault(src, []).append(v)
        market = {}
        for sym in ["BTC/USDT"] + [s for s in SYMBOLS if s != "BTC/USDT"]:
            cur.execute("SELECT (SELECT close FROM market.ohlcv WHERE symbol=%s AND timeframe='1h' AND ts <= %s "
                        "ORDER BY ts DESC LIMIT 1) / (SELECT close FROM market.ohlcv WHERE symbol=%s AND "
                        "timeframe='1h' AND ts >= %s ORDER BY ts LIMIT 1) - 1", (sym, until, sym, AB_START))
            r = cur.fetchone()[0]
            market[sym] = round(float(r) * 100, 2) if r is not None else None
        valid = [v for v in market.values() if v is not None]
        market = {"BTC/USDT": market["BTC/USDT"],
                  "cesta (5 pares, mismo peso)": round(sum(valid) / len(valid), 2) if valid else None}
        cur.execute("SELECT var95 FROM risk.mc_var WHERE scope = 'portfolio:hrp' AND horizon_days = 1 "
                    "ORDER BY ts DESC LIMIT 1")
        var = cur.fetchone()
    return {"since": (until - timedelta(days=7)).date().isoformat(), "until": until.date().isoformat(),
            "ab_start": AB_START.strftime("%Y-%m-%d %H:%M UTC"), "bots": bots, "market": market,
            "risk": {"VaR95 diario de la cartera HRP": round(var[0] * 100, 2) if var else None},
            "shadow": shadow_summary([(a, float(r) if r is not None else None) for a, r, _ in decisions]),
            "votes": {k: (sum(v) / len(v), len(v)) for k, v in votes.items()}}


def main() -> None:
    conn = connect()
    if conn is None:
        raise SystemExit("PostgreSQL no disponible")
    until = datetime.now(timezone.utc)
    with conn:
        md = render(collect(conn, until))
    REPORTS.mkdir(parents=True, exist_ok=True)
    out = REPORTS / f"semana_{until.date().isoformat()}.md"
    out.write_text(md)
    print(f"Informe guardado en {out}")


if __name__ == "__main__":
    main()
