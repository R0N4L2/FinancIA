"""Esquemas de salida estructurada de los agentes cripto."""
from typing import Literal

from pydantic import BaseModel, Field


class TechnicalView(BaseModel):
    symbol: str
    bias: Literal["bullish", "bearish", "neutral"]
    strength: float = Field(description="Fuerza de la tendencia, entre 0 y 1")
    key_levels: str = Field(description="Soportes y resistencias relevantes")
    notes: str


class TechnicalReport(BaseModel):
    views: list[TechnicalView]
    market_regime: str = Field(description="Régimen general del mercado: tendencia, rango, alta volatilidad...")


class TradeDecision(BaseModel):
    symbol: str
    action: Literal["BUY", "SELL", "HOLD"]
    confidence: float = Field(description="Confianza entre 0 y 1")
    size_pct: float = Field(description="Para BUY: fracción del capital total a invertir (0.05 = 5%)")
    rationale: str


class TraderPlan(BaseModel):
    decisions: list[TradeDecision]
    summary: str


class ApprovedOrder(BaseModel):
    symbol: str
    side: Literal["BUY", "SELL"]
    size_pct: float = Field(description="Para BUY: fracción del capital total. Para SELL se ignora: se cierra la posición.")
    reason: str


class RiskReview(BaseModel):
    orders: list[ApprovedOrder]
    summary: str


class Lessons(BaseModel):
    lessons: list[str] = Field(description="Como máximo 8 lecciones concretas y accionables")


class Order(BaseModel):
    """Orden final, ya validada por los límites duros del código."""
    symbol: str
    side: Literal["BUY", "SELL"]
    notional_usd: float = 0.0
    reason: str
