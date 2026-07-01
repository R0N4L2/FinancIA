#!/usr/bin/env python3
"""CLI del Agente Financiero IA."""

import sys
from rich.console import Console
from rich.panel import Panel
from rich.markdown import Markdown
from rich.prompt import Prompt
from agent.financial_agent import chat

console = Console()


def main():
    console.print(Panel.fit(
        "[bold cyan]Agente Financiero IA[/bold cyan]\n"
        "[dim]Análisis crypto · Predicción ML · Paper Trading[/dim]\n"
        "[dim]Exchanges: Binance · Coinbase · Kraken · +100 más via ccxt[/dim]\n\n"
        "[yellow]Escribe 'salir' para terminar[/yellow]",
        border_style="cyan"
    ))

    history = []

    examples = [
        "Analiza BTC/USDT y dame una recomendación",
        "Predice el precio de ETH/USDT para los próximos 7 días",
        "Compra 0.1 BTC en paper trading",
        "Muéstrame mi portafolio actual",
        "Analiza el precio de AAPL (Apple)",
    ]

    console.print("\n[dim]Ejemplos de consultas:[/dim]")
    for ex in examples:
        console.print(f"  [dim]→ {ex}[/dim]")
    console.print()

    while True:
        try:
            user_input = Prompt.ask("[bold green]Tú[/bold green]").strip()
        except (KeyboardInterrupt, EOFError):
            console.print("\n[dim]Hasta luego.[/dim]")
            break

        if not user_input:
            continue
        if user_input.lower() in ("salir", "exit", "quit"):
            console.print("[dim]Hasta luego.[/dim]")
            break

        with console.status("[cyan]Analizando...[/cyan]", spinner="dots"):
            try:
                response, history = chat(user_input, history)
            except Exception as e:
                console.print(f"[red]Error:[/red] {e}")
                continue

        console.print()
        console.print(Panel(
            Markdown(response),
            title="[bold cyan]Agente Financiero[/bold cyan]",
            border_style="cyan"
        ))
        console.print()


if __name__ == "__main__":
    main()
