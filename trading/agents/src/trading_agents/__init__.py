"""Sistema multiagente de paper trading con Claude."""
import argparse
import time

from rich.console import Console
from rich.table import Table

from .broker import AlpacaPaperBroker, LocalPaperBroker
from .config import load_settings
from .graph import build_graph

console = Console()


def _report(state: dict) -> None:
    for err in state.get("errors", []):
        console.print(f"[yellow]⚠ {err}[/yellow]")

    if signals := state.get("signals"):
        t = Table(title="Señales del analista")
        for col in ("Símbolo", "Acción", "Confianza", "Motivo"):
            t.add_column(col)
        for s in signals:
            color = {"BUY": "green", "SELL": "red"}.get(s.action, "white")
            t.add_row(s.symbol, f"[{color}]{s.action}[/{color}]", f"{s.confidence:.2f}", s.rationale)
        console.print(t)

    if review := state.get("review"):
        console.print(f"[bold]Gestor de riesgo:[/bold] {review.summary}")
    for r in state.get("rejected", []):
        console.print(f"[yellow]✗ Bloqueada por límites:[/yellow] {r}")
    for o in state.get("orders", []):
        console.print(f"[cyan]→ Orden:[/cyan] {o.side} {o.symbol} ${o.notional_usd:,.2f} — {o.reason}")
    for f in state.get("fills", []):
        console.print(f"[green]✓ Ejecutada (paper):[/green] {f}")

    if p := state.get("portfolio"):
        console.print(f"Cartera antes del ciclo: equity ${p['equity']:,.2f} · efectivo ${p['cash']:,.2f} · "
                      f"posiciones {list(p['positions'])}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Agentes de IA para paper trading")
    parser.add_argument("--dry-run", action="store_true", help="Analiza y propone órdenes sin ejecutarlas")
    parser.add_argument("--every", type=int, metavar="MIN", help="Repetir el ciclo cada N minutos")
    args = parser.parse_args()

    settings = load_settings()
    if settings.use_alpaca:
        broker = AlpacaPaperBroker(settings.alpaca_key, settings.alpaca_secret)
        console.print("[bold]Broker:[/bold] Alpaca (cuenta paper)")
    else:
        broker = LocalPaperBroker(settings.state_file, settings.initial_cash)
        console.print(f"[bold]Broker:[/bold] simulador local ({settings.state_file})")
    console.print(f"[bold]Modelo:[/bold] {settings.model} · [bold]Símbolos:[/bold] {', '.join(settings.symbols)}")

    graph = build_graph(settings, broker, dry_run=args.dry_run)
    while True:
        console.rule("Ciclo de trading (paper)")
        try:
            _report(graph.invoke({}))
        except Exception as e:
            console.print(f"[red]Error en el ciclo: {e}[/red]")
        if not args.every:
            break
        time.sleep(args.every * 60)
