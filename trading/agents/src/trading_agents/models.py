"""Esquemas de las respuestas estructuradas de los agentes."""
from typing import Literal

from pydantic import BaseModel, Field


class TradeSignal(BaseModel):
    symbol: str
    action: Literal["BUY", "SELL", "HOLD"]
    confidence: float = Field(description="Confianza entre 0 y 1")
    rationale: str


class AnalystReport(BaseModel):
    signals: list[TradeSignal]


class ProposedOrder(BaseModel):
    symbol: str
    side: Literal["BUY", "SELL"]
    position_pct: float = Field(description="Para BUY: fracción del capital total a invertir (0.03 = 3%). Para SELL se ignora: se cierra la posición.")
    reason: str


class RiskReview(BaseModel):
    orders: list[ProposedOrder]
    summary: str


class Order(BaseModel):
    """Orden final, ya validada por los límites duros del código."""
    symbol: str
    side: Literal["BUY", "SELL"]
    notional_usd: float = 0.0
    reason: str
