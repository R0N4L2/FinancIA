"""Configuración del sistema. Se niega a arrancar fuera de paper trading."""
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


def _env_bool(name: str, default: str = "true") -> bool:
    return os.getenv(name, default).strip().lower() in ("1", "true", "yes", "si", "sí")


@dataclass(frozen=True)
class Settings:
    model: str
    symbols: list[str]
    max_position_pct: float
    max_daily_loss_pct: float
    min_confidence: float
    initial_cash: float
    state_file: Path
    alpaca_key: str | None
    alpaca_secret: str | None

    @property
    def use_alpaca(self) -> bool:
        return bool(self.alpaca_key and self.alpaca_secret)


def load_settings() -> Settings:
    load_dotenv()

    if os.getenv("TRADING_MODE", "paper").strip().lower() != "paper":
        raise SystemExit("TRADING_MODE debe ser 'paper'. Este sistema no opera con dinero real.")

    alpaca_key = os.getenv("ALPACA_API_KEY") or None
    alpaca_secret = os.getenv("ALPACA_SECRET_KEY") or None
    if alpaca_key and not _env_bool("ALPACA_PAPER"):
        raise SystemExit("ALPACA_PAPER debe ser 'true'. Este sistema solo usa la cuenta paper de Alpaca.")

    symbols = [s.strip().upper() for s in os.getenv("SYMBOLS", "AAPL,MSFT,NVDA,SPY").split(",") if s.strip()]

    return Settings(
        model=os.getenv("CLAUDE_MODEL", "claude-opus-5-5"),
        symbols=symbols,
        max_position_pct=float(os.getenv("MAX_POSITION_PCT", "0.05")),
        max_daily_loss_pct=float(os.getenv("MAX_DAILY_LOSS_PCT", "0.02")),
        min_confidence=float(os.getenv("MIN_CONFIDENCE", "0.6")),
        initial_cash=float(os.getenv("PAPER_INITIAL_CASH", "100000")),
        state_file=Path(os.getenv("PAPER_STATE_FILE", "paper_portfolio.json")),
        alpaca_key=alpaca_key,
        alpaca_secret=alpaca_secret,
    )
