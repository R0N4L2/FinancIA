"""Verifica que el entorno de agentes de trading está listo."""
import os

from dotenv import load_dotenv
from rich import print

load_dotenv()

import anthropic, ccxt, langgraph, vectorbt, yfinance as yf  # noqa: E401,F401

print("[green]✓ Librerías instaladas[/green]")

df = yf.download("SPY", period="5d", progress=False)
print(f"[green]✓ Datos de mercado (yfinance): {len(df)} velas de SPY[/green]")

for var in ("ANTHROPIC_API_KEY", "ALPACA_API_KEY", "EXCHANGE_API_KEY"):
    estado = "[green]configurada[/green]" if os.getenv(var) else "[yellow]falta[/yellow]"
    print(f"  {var}: {estado}")

print(f"Modo de trading: [bold]{os.getenv('TRADING_MODE', 'paper')}[/bold]")
