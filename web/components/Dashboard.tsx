"use client";

import { useEffect, useMemo, useState } from "react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { supabase, type OhlcvRow, type PredictionRow, type KpiRow } from "@/lib/supabase";

type SymbolPair = { asset_class: string; symbol: string };

const MAX_CANDLES = 730; // ~2 años de velas diarias, suficiente para el gráfico sin sobrecargar el cliente
const MAX_KPI_ROWS = 300; // suficiente para cubrir la corrida actual + varias anteriores por símbolo

const ASSET_TYPE_LABEL: Record<string, string> = {
  crypto: "Cripto",
  stock: "Acción",
  etf: "ETF",
};

type KpiMeta = { label: string; group: string };

const KPI_META: Record<string, KpiMeta> = {
  volatility_annualized_pct: { label: "Volatilidad anualizada", group: "Universales" },
  max_drawdown_pct: { label: "Drawdown máximo", group: "Universales" },
  sharpe_ratio: { label: "Sharpe Ratio", group: "Universales" },
  rsi_14: { label: "RSI (14)", group: "Universales" },
  daily_range_pct: { label: "Rango diario (High-Low)", group: "Universales" },
  beta: { label: "Beta", group: "Universales" },
  per: { label: "PER", group: "Fundamentales" },
  pb_ratio: { label: "P/B", group: "Fundamentales" },
  roe_pct: { label: "ROE", group: "Fundamentales" },
  dividend_yield_pct: { label: "Dividend Yield", group: "Fundamentales" },
  ev_ebitda: { label: "EV/EBITDA", group: "Fundamentales" },
  etf_aum_usd: { label: "AUM", group: "Fundamentales" },
  etf_expense_ratio_pct: { label: "Expense Ratio (TER)", group: "Fundamentales" },
  tvl_usd: { label: "TVL", group: "On-chain" },
  active_addresses: { label: "Direcciones activas (BTC)", group: "On-chain" },
  circulating_supply: { label: "Oferta circulante", group: "On-chain" },
};

const GROUP_ORDER = ["Universales", "Fundamentales", "On-chain"];

function formatKpiValue(value: number, unit: string | null): string {
  if (unit === "%") return `${value.toFixed(2)}%`;
  if (unit === "usd") return `$${value.toLocaleString("en-US", { maximumFractionDigits: 0 })}`;
  if (unit === "count") return value.toLocaleString("en-US", { maximumFractionDigits: 0 });
  return value.toFixed(2);
}

function keyOf(p: SymbolPair) {
  return `${p.asset_class}::${p.symbol}`;
}

export default function Dashboard({ symbols }: { symbols: SymbolPair[] }) {
  const [selected, setSelected] = useState<SymbolPair>(symbols[0]);
  const [ohlcv, setOhlcv] = useState<OhlcvRow[]>([]);
  const [predictions, setPredictions] = useState<PredictionRow[]>([]);
  const [kpiRows, setKpiRows] = useState<KpiRow[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);

    async function load() {
      const [ohlcvRes, predRes, kpiRes] = await Promise.all([
        supabase
          .from("ohlcv")
          .select("asset_class, symbol, timeframe, ts, open, high, low, close, volume, source")
          .eq("asset_class", selected.asset_class)
          .eq("symbol", selected.symbol)
          .eq("timeframe", "1d")
          .order("ts", { ascending: false })
          .limit(MAX_CANDLES),
        supabase
          .from("predictions")
          .select("*")
          .eq("asset_class", selected.asset_class)
          .eq("symbol", selected.symbol)
          .order("created_at", { ascending: false })
          .limit(50),
        supabase
          .from("kpis")
          .select("*")
          .eq("asset_class", selected.asset_class)
          .eq("symbol", selected.symbol)
          .order("computed_at", { ascending: false })
          .limit(MAX_KPI_ROWS),
      ]);

      if (cancelled) return;

      if (ohlcvRes.error) console.error("Error cargando ohlcv:", ohlcvRes.error.message);
      if (predRes.error) console.error("Error cargando predictions:", predRes.error.message);
      if (kpiRes.error) console.error("Error cargando kpis:", kpiRes.error.message);

      setOhlcv((ohlcvRes.data ?? []).slice().reverse());
      setPredictions(predRes.data ?? []);
      setKpiRows(kpiRes.data ?? []);
      setLoading(false);
    }

    load();
    return () => {
      cancelled = true;
    };
  }, [selected]);

  const chartData = useMemo(
    () =>
      ohlcv.map((row) => ({
        date: new Date(row.ts).toLocaleDateString("es-EC", { year: "2-digit", month: "short", day: "numeric" }),
        close: row.close,
      })),
    [ohlcv]
  );

  const predKpis = useMemo(() => {
    const evaluated = predictions.filter((p) => p.actual_price !== null);
    if (evaluated.length === 0) return null;

    const errors = evaluated.map(
      (p) => (Math.abs(p.predicted_price - (p.actual_price as number)) / (p.actual_price as number)) * 100
    );
    const avgError = errors.reduce((a, b) => a + b, 0) / errors.length;

    const correct = evaluated.filter((p) => {
      const actualDirection = (p.actual_price as number) > p.last_price ? "bullish" : "bearish";
      return p.direction === actualDirection;
    }).length;

    return {
      nPredictions: evaluated.length,
      avgAbsPctError: avgError.toFixed(2),
      directionAccuracyPct: ((correct / evaluated.length) * 100).toFixed(1),
    };
  }, [predictions]);

  const assetKpiGroups = useMemo(() => {
    const byName = new Map<string, KpiRow[]>();
    for (const row of kpiRows) {
      const arr = byName.get(row.kpi_name) ?? [];
      arr.push(row);
      byName.set(row.kpi_name, arr);
    }

    const groups = new Map<string, { name: string; label: string; value: number; unit: string | null; delta: number | null }[]>();
    for (const [name, rows] of byName) {
      // rows viene ordenado desc por computed_at (la query ya trae ese orden).
      const latest = rows[0];
      if (latest.kpi_value === null) continue;
      const previous = rows.find((r) => r.computed_at !== latest.computed_at && r.kpi_value !== null);
      const meta = KPI_META[name] ?? { label: name, group: "Otros" };
      const item = {
        name,
        label: meta.label,
        value: latest.kpi_value,
        unit: latest.kpi_unit,
        delta: previous && previous.kpi_value !== null ? latest.kpi_value - previous.kpi_value : null,
      };
      const arr = groups.get(meta.group) ?? [];
      arr.push(item);
      groups.set(meta.group, arr);
    }
    for (const arr of groups.values()) arr.sort((a, b) => a.label.localeCompare(b.label));
    return groups;
  }, [kpiRows]);

  const assetTypeLabel = kpiRows[0] ? ASSET_TYPE_LABEL[kpiRows[0].asset_type] ?? kpiRows[0].asset_type : null;

  return (
    <div>
      <div className="card">
        <label htmlFor="symbol-select">Símbolo</label>
        <br />
        <br />
        <select
          id="symbol-select"
          value={keyOf(selected)}
          onChange={(e) => {
            const found = symbols.find((s) => keyOf(s) === e.target.value);
            if (found) setSelected(found);
          }}
        >
          {symbols.map((s) => (
            <option key={keyOf(s)} value={keyOf(s)}>
              [{s.asset_class}] {s.symbol}
            </option>
          ))}
        </select>
        {assetTypeLabel && (
          <>
            {" "}
            <span className="badge">{assetTypeLabel}</span>
          </>
        )}
      </div>

      {predKpis && (
        <div className="kpi-grid">
          <div className="kpi">
            <div className="label">Predicciones evaluadas</div>
            <div className="value">{predKpis.nPredictions}</div>
          </div>
          <div className="kpi">
            <div className="label">Error % promedio</div>
            <div className="value">{predKpis.avgAbsPctError}%</div>
          </div>
          <div className="kpi">
            <div className="label">Acierto de dirección</div>
            <div className="value">{predKpis.directionAccuracyPct}%</div>
          </div>
        </div>
      )}

      <div className="card">
        <h3>KPIs financieros — {selected.symbol}</h3>
        {assetKpiGroups.size === 0 ? (
          <p className="muted">
            Sin KPIs sincronizados todavía para este símbolo. Se calculan en cada corrida de scripts/compute_kpis.py.
          </p>
        ) : (
          GROUP_ORDER.filter((g) => assetKpiGroups.has(g)).map((group) => (
            <div key={group}>
              <h4 className="muted">{group}</h4>
              <div className="kpi-grid">
                {assetKpiGroups.get(group)!.map((item) => (
                  <div className="kpi" key={item.name}>
                    <div className="label">{item.label}</div>
                    <div className="value">
                      {formatKpiValue(item.value, item.unit)}
                      {item.delta !== null && (
                        <span className={item.delta > 0 ? "bullish" : item.delta < 0 ? "bearish" : "muted"}>
                          {" "}
                          {item.delta > 0 ? "▲" : item.delta < 0 ? "▼" : "="}
                        </span>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          ))
        )}
      </div>

      <div className="card">
        <h3>Precio de cierre — {selected.symbol}</h3>
        {loading ? (
          <p className="muted">Cargando...</p>
        ) : chartData.length === 0 ? (
          <p className="muted">Sin velas sincronizadas todavía para este símbolo.</p>
        ) : (
          <ResponsiveContainer width="100%" height={320}>
            <LineChart data={chartData}>
              <CartesianGrid strokeDasharray="3 3" stroke="#232733" />
              <XAxis dataKey="date" tick={{ fill: "#8a8f9a", fontSize: 11 }} minTickGap={40} />
              <YAxis tick={{ fill: "#8a8f9a", fontSize: 11 }} domain={["auto", "auto"]} />
              <Tooltip
                contentStyle={{ background: "#131722", border: "1px solid #232733", fontSize: 12 }}
                labelStyle={{ color: "#e6e8eb" }}
              />
              <Line type="monotone" dataKey="close" stroke="#26a69a" dot={false} strokeWidth={1.5} />
            </LineChart>
          </ResponsiveContainer>
        )}
      </div>

      <div className="card">
        <h3>Predicciones recientes</h3>
        {predictions.length === 0 ? (
          <p className="muted">Sin predicciones sincronizadas todavía para este símbolo.</p>
        ) : (
          <table>
            <thead>
              <tr>
                <th>Fecha</th>
                <th>Horizonte</th>
                <th>Dirección</th>
                <th>Cambio esperado</th>
                <th>Precio real</th>
                <th>MAPE backtest</th>
              </tr>
            </thead>
            <tbody>
              {predictions.map((p) => (
                <tr key={p.source_id}>
                  <td>{new Date(p.created_at).toLocaleDateString("es-EC")}</td>
                  <td>{p.horizon_days}d</td>
                  <td className={p.direction === "bullish" ? "bullish" : "bearish"}>{p.direction}</td>
                  <td>{p.expected_change_pct.toFixed(2)}%</td>
                  <td>{p.actual_price !== null ? p.actual_price.toFixed(2) : "—"}</td>
                  <td>{p.model_mape_pct !== null ? `${p.model_mape_pct.toFixed(2)}%` : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
