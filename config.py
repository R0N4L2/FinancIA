import os
from dotenv import load_dotenv

load_dotenv()

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5")  # se puede cambiar en .env

EXCHANGES = {
    "binance": {
        "apiKey": os.getenv("BINANCE_API_KEY", ""),
        "secret": os.getenv("BINANCE_SECRET", ""),
    },
    "coinbase": {
        "apiKey": os.getenv("COINBASE_API_KEY", ""),
        "secret": os.getenv("COINBASE_SECRET", ""),
    },
    "kraken": {
        "apiKey": os.getenv("KRAKEN_API_KEY", ""),
        "secret": os.getenv("KRAKEN_SECRET", ""),
    },
}

DEFAULT_EXCHANGE = "binance"
DEFAULT_SYMBOLS = ["BTC/USDT", "ETH/USDT", "SOL/USDT"]
PREDICTION_PERIODS = 7  # días a predecir

# PostgreSQL local: el esquema `financia` vive en la misma base que trading/trader-ia
FINANCIA_DB_DSN = os.getenv("FINANCIA_DB_DSN", "dbname=trader_ia")
# Base de trading/trader-ia (bots en dry-run, riesgo, decisiones de IA): solo lectura desde FinancIA
TRADER_DB_DSN = os.getenv("TRADER_DB_DSN", "dbname=trader_ia")
