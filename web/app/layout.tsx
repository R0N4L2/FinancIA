import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "FinancIA — Dashboard",
  description: "Precios históricos y predicciones ML de FinancIA, servidos desde Supabase.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="es">
      <body>{children}</body>
    </html>
  );
}
