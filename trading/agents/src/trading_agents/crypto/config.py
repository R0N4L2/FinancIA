"""Configuración del sistema cripto. Solo paper trading: no hay ningún camino a dinero real."""
import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

from .sentiment import DEFAULT_FEEDS, DEFAULT_MODEL


def _f(name: str, default: str) -> float:
    return float(os.getenv(name, default))


@dataclass(frozen=True)
class CryptoSettings:
    model: str
    exchange_id: str
    symbols: list[str]
    timeframe: str
    use_news: bool
    initial_cash: float
    fee_pct: float
    slippage_pct: float
    max_position_pct: float
    max_total_exposure_pct: float
    max_daily_loss_pct: float
    min_confidence: float
    stop_loss_atr: float
    take_profit_atr: float
    min_order_usd: float
    reflect_every: int
    data_dir: Path
    use_sentiment: bool = False
    sentiment_model: str = DEFAULT_MODEL
    news_feeds: list[str] = field(default_factory=lambda: list(DEFAULT_FEEDS))

    @property
    def state_file(self) -> Path:
        return self.data_dir / "crypto_portfolio.json"

    @property
    def memory_file(self) -> Path:
        return self.data_dir / "crypto_memory.json"


def load_crypto_settings() -> CryptoSettings:
    load_dotenv()
    if os.getenv("TRADING_MODE", "paper").strip().lower() != "paper":
        raise SystemExit("TRADING_MODE debe ser 'paper'. Este sistema no opera con dinero real.")

    symbols = [s.strip().upper() for s in
               os.getenv("CRYPTO_SYMBOLS", "BTC/USDT,ETH/USDT,SOL/USDT").split(",") if s.strip()]
    data_dir = Path(os.getenv("CRYPTO_DATA_DIR", "data"))
    data_dir.mkdir(parents=True, exist_ok=True)
    feeds = [f.strip() for f in os.getenv("CRYPTO_NEWS_FEEDS", "").split(",") if f.strip()]

    return CryptoSettings(
        model=os.getenv("CLAUDE_MODEL", "claude-opus-5-5"),
        exchange_id=os.getenv("CRYPTO_DATA_EXCHANGE", "binance"),
        symbols=symbols,
        timeframe=os.getenv("CRYPTO_TIMEFRAME", "4h"),
        use_news=os.getenv("CRYPTO_USE_NEWS", "true").strip().lower() == "true",
        initial_cash=_f("CRYPTO_INITIAL_CASH", "10000"),
        fee_pct=_f("CRYPTO_FEE_PCT", "0.001"),
        slippage_pct=_f("CRYPTO_SLIPPAGE_PCT", "0.0005"),
        max_position_pct=_f("CRYPTO_MAX_POSITION_PCT", "0.10"),
        max_total_exposure_pct=_f("CRYPTO_MAX_EXPOSURE_PCT", "0.50"),
        max_daily_loss_pct=_f("CRYPTO_MAX_DAILY_LOSS_PCT", "0.03"),
        min_confidence=_f("CRYPTO_MIN_CONFIDENCE", "0.6"),
        stop_loss_atr=_f("CRYPTO_STOP_LOSS_ATR", "2.0"),
        take_profit_atr=_f("CRYPTO_TAKE_PROFIT_ATR", "4.0"),
        min_order_usd=_f("CRYPTO_MIN_ORDER_USD", "10"),
        reflect_every=int(os.getenv("CRYPTO_REFLECT_EVERY", "6")),
        data_dir=data_dir,
        use_sentiment=os.getenv("CRYPTO_USE_SENTIMENT", "true").strip().lower() == "true",
        sentiment_model=os.getenv("CRYPTO_SENTIMENT_MODEL", DEFAULT_MODEL),
        news_feeds=feeds or list(DEFAULT_FEEDS),
    )
