"""Carga y gestiona connections.json como fuente única de verdad para toda la app."""

import json
import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

_CONFIG_PATH = Path(__file__).parent / "connections.json"


def load_connections() -> dict:
    with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
        cfg = json.load(f)

    # Inyectar API keys desde .env (no se guardan en el JSON)
    env_keys = {
        "binance":  ("BINANCE_API_KEY",  "BINANCE_SECRET",  None),
        "coinbase": ("COINBASE_API_KEY", "COINBASE_SECRET", None),
        "kraken":   ("KRAKEN_API_KEY",   "KRAKEN_SECRET",   None),
        "okx":      ("OKX_API_KEY",      "OKX_SECRET",      "OKX_PASSPHRASE"),
        "bybit":    ("BYBIT_API_KEY",     "BYBIT_SECRET",    None),
        "kucoin":   ("KUCOIN_API_KEY",    "KUCOIN_SECRET",   "KUCOIN_PASSPHRASE"),
    }
    for exchange, (key_var, secret_var, pass_var) in env_keys.items():
        if exchange in cfg["exchanges"]:
            cfg["exchanges"][exchange]["apiKey"] = os.getenv(key_var, "")
            cfg["exchanges"][exchange]["secret"] = os.getenv(secret_var, "")
            if pass_var:
                cfg["exchanges"][exchange]["passphrase"] = os.getenv(pass_var, "")

    return cfg


def save_connections(cfg: dict) -> None:
    """Guarda cambios al JSON (sin escribir keys sensibles)."""
    safe = json.loads(json.dumps(cfg))
    for ex in safe.get("exchanges", {}).values():
        ex["apiKey"] = ""
        ex["secret"] = ""
        ex.pop("passphrase", None)
    with open(_CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(safe, f, indent=2, ensure_ascii=False)


def get_enabled_exchanges(cfg: dict) -> list[str]:
    return [name for name, ex in cfg["exchanges"].items() if ex.get("enabled")]


def get_exchange_config(cfg: dict, name: str) -> dict:
    return cfg["exchanges"].get(name, {})


def get_watchlist(cfg: dict) -> list[str]:
    return cfg.get("watchlist", [])


def get_default_exchange(cfg: dict) -> str:
    return cfg.get("defaultExchange", "binance")


# Instancia global — cualquier módulo hace: from config_loader import CONN
CONN = load_connections()
