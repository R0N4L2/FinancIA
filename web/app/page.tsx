import Dashboard from "@/components/Dashboard";
import { supabase } from "@/lib/supabase";

export const revalidate = 300; // el pipeline diario corre una vez al día; 5 min alcanza de sobra

type SymbolPair = { asset_class: string; symbol: string };

async function getSymbols(): Promise<SymbolPair[]> {
  const { data, error } = await supabase.rpc("distinct_symbols");
  if (error) {
    console.error("Error cargando símbolos desde Supabase:", error.message);
    return [];
  }
  return (data as SymbolPair[]) ?? [];
}

export default async function Home() {
  const symbols = await getSymbols();

  return (
    <main className="container">
      <h1>FinancIA — Dashboard</h1>
      <p className="muted">
        Precios históricos y predicciones del modelo ML, sincronizados diariamente desde la base local a Supabase.
      </p>
      {symbols.length === 0 ? (
        <div className="card">
          <p>
            Todavía no hay datos en Supabase. Corré <code>scripts/sync_supabase.py</code> (o esperá al próximo
            <code> daily_run.bat</code>) para sincronizar la base histórica local.
          </p>
        </div>
      ) : (
        <Dashboard symbols={symbols} />
      )}
    </main>
  );
}
