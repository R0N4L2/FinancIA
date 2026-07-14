import { createClient } from "@supabase/supabase-js";

const supabaseUrl = process.env.NEXT_PUBLIC_SUPABASE_URL;
const supabaseAnonKey = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY;

// Placeholder válido para que createClient no explote en build time (SSG) cuando
// las env vars todavía no están configuradas en Vercel. En runtime, si faltan de
// verdad, las queries devuelven error y la UI muestra el estado "sin datos".
export const supabase = createClient(supabaseUrl || "https://placeholder.supabase.co", supabaseAnonKey || "placeholder");

export type OhlcvRow = {
  asset_class: string;
  symbol: string;
  timeframe: string;
  ts: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  source: string;
};

export type PredictionRow = {
  source_id: number;
  created_at: string;
  asset_class: string;
  symbol: string;
  horizon_days: number;
  last_price: number;
  predicted_price: number;
  direction: string;
  expected_change_pct: number;
  model_mape_pct: number | null;
  target_date: string;
  actual_price: number | null;
  evaluated_at: string | null;
};

export type KpiRow = {
  id: number;
  computed_at: string;
  asset_class: string;
  asset_type: string;
  symbol: string;
  kpi_name: string;
  kpi_value: number | null;
  kpi_unit: string | null;
  source: string;
};
