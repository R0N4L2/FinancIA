"""Sistema multiagente de paper trading de criptomonedas con Claude."""
import argparse
import json
import time

from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.table import Table

from .broker import CryptoPaperBroker
from .config import load_crypto_settings
from .graph import build_crypto_graph
from .memory import Memory
from .metrics import performance

console = Console()


def _report(state: dict, verbose: bool) -> None:
    for err in state.get("errors", []):
        console.print(f"[yellow]⚠ {err}[/yellow]")
    if ctx := state.get("context"):
        console.print(f"[bold]Contexto:[/bold] {json.dumps(ctx, ensure_ascii=False)}")
    for f in state.get("exit_fills", []):
        console.print(f"[magenta]⛔ Salida automática:[/magenta] {f['symbol']} — {f['reason']}")

    if tech := state.get("technical"):
        console.print(f"[bold]Régimen de mercado:[/bold] {tech.market_regime}")
    if verbose:
        for key, title in [("news", "Noticias"), ("bull_case", "Caso alcista"), ("bear_case", "Caso bajista")]:
            if state.get(key):
                console.print(Panel(Markdown(state[key]), title=title))

    if plan := state.get("plan"):
        t = Table(title="Decisiones del trader")
        for col in ("Activo", "Acción", "Confianza", "Tamaño", "Motivo"):
            t.add_column(col)
        for d in plan.decisions:
            color = {"BUY": "green", "SELL": "red"}.get(d.action, "white")
            t.add_row(d.symbol, f"[{color}]{d.action}[/{color}]", f"{d.confidence:.2f}",
                      f"{d.size_pct:.1%}" if d.action == "BUY" else "-", d.rationale)
        console.print(t)

    if review := state.get("review"):
        console.print(f"[bold]Gestor de riesgo:[/bold] {review.summary}")
    for r in state.get("rejected", []):
        console.print(f"[yellow]✗ Bloqueada por límites:[/yellow] {r}")
    for o in state.get("orders", []):
        console.print(f"[cyan]→ Orden:[/cyan] {o.side} {o.symbol} ${o.notional_usd:,.2f} — {o.reason}")
    for f in state.get("fills", []):
        pnl = f" · PnL ${f['pnl']:,.2f}" if f["pnl"] is not None else ""
        console.print(f"[green]✓ Ejecutada (paper):[/green] {f['side']} {f['qty']} {f['symbol']} "
                      f"@ {f['price']} · comisión ${f['fee']}{pnl}")
    if lessons := state.get("lessons"):
        console.print(Panel("\n".join(f"• {x}" for x in lessons), title="Lecciones actualizadas"))


def _print_performance(broker: CryptoPaperBroker, prices: dict) -> None:
    p = broker.portfolio(prices)
    console.print(f"[bold]Cartera:[/bold] equity ${p['equity']:,.2f} · efectivo ${p['cash']:,.2f} · "
                  f"exposición ${p['exposure_usd']:,.2f}")
    for sym, pos in p["positions"].items():
        console.print(f"  {sym}: {pos['qty']:.6f} @ {pos['entry_price']:.4f} · ahora {pos['price']} "
                      f"({pos['unrealized_pnl_pct']:+.2f}%) · stop {pos['stop_price']:.4f} · "
                      f"objetivo {pos['take_profit_price']:.4f}")
    console.print(f"[bold]Rendimiento:[/bold] {json.dumps(performance(broker.state), ensure_ascii=False)}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Agentes de IA para paper trading de criptomonedas")
    parser.add_argument("--dry-run", action="store_true", help="Analiza y propone sin ejecutar ni guardar nada")
    parser.add_argument("--every", type=int, metavar="MIN", help="Repetir el ciclo cada N minutos")
    parser.add_argument("--report", action="store_true", help="Solo mostrar cartera y métricas")
    parser.add_argument("--verbose", "-v", action="store_true", help="Mostrar noticias y el debate completo")
    args = parser.parse_args()

    s = load_crypto_settings()
    broker = CryptoPaperBroker(s.state_file, s.initial_cash, s.fee_pct, s.slippage_pct,
                               s.stop_loss_atr, s.take_profit_atr)
    memory = Memory(s.memory_file)

    if args.report:
        _print_performance(broker, {})
        if memory.lessons:
            console.print(Panel("\n".join(f"• {x}" for x in memory.lessons), title="Lecciones"))
        return

    console.print(f"[bold]Modelo:[/bold] {s.model} · [bold]Activos:[/bold] {', '.join(s.symbols)} · "
                  f"[bold]Velas:[/bold] {s.timeframe} · [bold]Datos:[/bold] {s.exchange_id} · "
                  f"[bold]Broker:[/bold] simulador paper ({s.state_file})")
    graph = build_crypto_graph(s, broker, memory, dry_run=args.dry_run)

    while True:
        console.rule(f"Ciclo cripto (paper){' · DRY RUN' if args.dry_run else ''}")
        try:
            state = graph.invoke({})
            _report(state, args.verbose)
            _print_performance(broker, state.get("prices", {}))
        except Exception as e:
            console.print(f"[red]Error en el ciclo: {e}[/red]")
        if not args.every:
            break
        time.sleep(args.every * 60)
