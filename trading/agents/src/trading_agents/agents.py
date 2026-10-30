"""Agentes de IA (analista y gestor de riesgo) y límites duros de riesgo en código."""
import json

import anthropic

from .config import Settings
from .models import AnalystReport, Order, RiskReview, TradeSignal

_client: anthropic.Anthropic | None = None


class AgentError(RuntimeError):
    pass


def _ask(settings: Settings, system: str, user: str, schema: type):
    global _client
    _client = _client or anthropic.Anthropic()
    response = _client.beta.messages.parse(
        model=settings.model,
        max_tokens=16000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        output_config={"effort": "high"},
        system=system,
        messages=[{"role": "user", "content": user}],
        output_format=schema,
    )
    if response.stop_reason == "refusal":
        raise AgentError(f"El modelo rechazó la petición: {response.stop_details}")
    if response.parsed_output is None:
        raise AgentError(f"Respuesta sin datos estructurados (stop_reason={response.stop_reason})")
    return response.parsed_output


ANALYST_SYSTEM = """Eres un analista cuantitativo de mercados. Recibes indicadores técnicos diarios ya calculados
para varios activos. Para cada activo emite una señal BUY, SELL o HOLD con una confianza entre 0 y 1
y una justificación breve basada solo en los datos recibidos. Sé conservador: si las señales son mixtas
o débiles, responde HOLD. SELL significa salir de una posición existente, no abrir cortos.
Emite exactamente una señal por cada activo recibido."""


def analyst(settings: Settings, snapshots: list[dict]) -> list[TradeSignal]:
    report: AnalystReport = _ask(
        settings, ANALYST_SYSTEM,
        "Datos de mercado:\n" + json.dumps(snapshots, indent=2), AnalystReport)
    return report.signals


RISK_SYSTEM = """Eres el gestor de riesgo de una cartera de paper trading. Recibes las señales del analista,
la cartera actual y los límites de riesgo. Decide qué órdenes ejecutar:
- BUY solo para señales BUY con confianza suficiente; dimensiona con position_pct sin superar el límite por posición.
- SELL para posiciones abiertas cuya señal sea SELL.
- Prioriza preservar capital; es válido no proponer ninguna orden.
Explica tu decisión en summary."""


def risk_manager(settings: Settings, signals: list[TradeSignal], portfolio: dict) -> RiskReview:
    payload = {
        "signals": [s.model_dump() for s in signals],
        "portfolio": portfolio,
        "limits": {"max_position_pct": settings.max_position_pct,
                   "max_daily_loss_pct": settings.max_daily_loss_pct,
                   "min_confidence": settings.min_confidence},
    }
    return _ask(settings, RISK_SYSTEM, json.dumps(payload, indent=2), RiskReview)


def enforce_limits(settings: Settings, review: RiskReview, signals: list[TradeSignal],
                   portfolio: dict) -> tuple[list[Order], list[str]]:
    """Límites duros: se aplican siempre, digan lo que digan los modelos."""
    signal_by_symbol = {s.symbol.upper(): s for s in signals}
    equity, cash = portfolio["equity"], portfolio["cash"]
    positions = portfolio["positions"]
    daily_loss_hit = equity < portfolio["start_of_day_equity"] * (1 - settings.max_daily_loss_pct)

    orders: list[Order] = []
    rejected: list[str] = []
    seen: set[str] = set()

    for p in review.orders:
        sym = p.symbol.upper()
        if sym in seen:
            rejected.append(f"{sym}: orden duplicada")
            continue
        seen.add(sym)
        if sym not in settings.symbols:
            rejected.append(f"{sym}: no está en la lista de símbolos permitidos")
            continue

        if p.side == "SELL":
            if sym not in positions:
                rejected.append(f"{sym}: SELL sin posición abierta")
                continue
            orders.append(Order(symbol=sym, side="SELL", reason=p.reason))
            continue

        signal = signal_by_symbol.get(sym)
        if daily_loss_hit:
            rejected.append(f"{sym}: pérdida diaria máxima alcanzada, compras bloqueadas")
            continue
        if not signal or signal.action != "BUY" or signal.confidence < settings.min_confidence:
            rejected.append(f"{sym}: el analista no respalda la compra con confianza suficiente")
            continue

        current = positions.get(sym, {}).get("market_value", 0.0)
        room = settings.max_position_pct * equity - current
        notional = min(max(p.position_pct, 0.0) * equity, room, cash)
        if notional < 1:
            rejected.append(f"{sym}: sin margen dentro del límite por posición o sin efectivo")
            continue
        cash -= notional
        orders.append(Order(symbol=sym, side="BUY", notional_usd=round(notional, 2), reason=p.reason))

    return orders, rejected
