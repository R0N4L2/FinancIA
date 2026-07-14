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
import { supabase, type OhlcvRow, type PredictionRow } from "@/lib/supabase";

type SymbolPair = { asset_class: string; symbol: string };

const MAX_CANDLES = 730; // ~2 años de velas diarias, suficiente para el gráfico sin sobrecargar el cliente

function keyOf(p: SymbolPair) {
  return `${p.asset_class}::${p.symbol}`;
}

export default function Dashboard({ symbols }: { symbols: SymbolPair[] }) {
  const [selected, setSelected] = useState<SymbolPair>(symbols[0]);
  const [ohlcv, setOhlcv] = useState<OhlcvRow[]>([]);
  const [predictions, setPredictions] = useState<PredictionRow[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);

    async function load() {
      const [ohlcvRes, predRes] = await Promise.all([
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
      ]);

      if (cancelled) return;

      if (ohlcvRes.error) console.error("Error cargando ohlcv:", ohlcvRes.error.message);
      if (predRes.error) console.error("Error cargando predictions:", predRes.error.message);

      setOhlcv((ohlcvRes.data ?? []).slice().reverse());
      setPredictions(predRes.data ?? []);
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

  const kpis = useMemo(() => {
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
      </div>

      {kpis && (
        <div className="kpi-grid">
          <div className="kpi">
            <div className="label">Predicciones evaluadas</div>
            <div className="value">{kpis.nPredictions}</div>
          </div>
          <div className="kpi">
            <div className="label">Error % promedio</div>
            <div className="value">{kpis.avgAbsPctError}%</div>
          </div>
          <div className="kpi">
            <div className="label">Acierto de dirección</div>
            <div className="value">{kpis.directionAccuracyPct}%</div>
          </div>
        </div>
      )}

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
