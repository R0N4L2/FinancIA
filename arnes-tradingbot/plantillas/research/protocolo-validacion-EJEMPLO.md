# Protocolo de validacion: macd_tendencia_v1 (declarado ANTES de correr)

- Fecha de declaracion (UTC): 2026-12-13
- Contrato: `~/trading-vault/DESIGN_APPROVED.md` v1, secciones 8 y 9 (7 umbrales cerrados).
- Notas del kit: 0540 (walk-forward, Monte Carlo, regimenes), 0545 (DSR, PBO, BH), 0550 (T, umbrales, alfa/beta).
- Este archivo se escribe y se confirma en git antes de la primera corrida de validacion.
  Cambiarlo despues de ver resultados invalida la validacion. Cualquier cambio se registra como un intento nuevo.

## 1. Universo de pruebas (familia declarada)
- Rejilla del contrato S8: MACD rapido {8, 12} x lento {21, 26} x senal {9} x multiplo ATR {1.5, 2, 2.5}.
  Son 12 configuraciones, todas con factor de costos 1.
- Mercados: `alpaca_paper` (SPY, QQQ, AAPL, MSFT, NVDA; 2020-07-27 a 2026-12-01) y
  `binance_testnet` (BTC/USDT, ETH/USDT; 2018-01-01 a 2026-12-01). Cada mercado se valida por separado.
- Estabilidad (umbral 5): sobre la configuracion base (12/26/9, ATR 2), cada parametro se mueve +-20 %:
  - rapido 10 y 14; lento 21 y 31; senal 7 y 11; ATR 1.6 y 2.4.
  - Son 8 corridas extra, que tambien cuentan como intentos.
- **N para DSR** = numero de configuraciones distintas (estrategia, parametros, mercado) registradas en
  `research/experiments.jsonl` al momento del calculo, incluidos los intentos fallidos y los de subagentes.
  No se descuentan los repetidos con distinto factor de costos (criterio conservador).

## 2. Series
- Cada corrida produce una curva de capital; se toma el cierre diario UTC y su retorno simple diario.
- Los calculos estadisticos usan float64. La unica frontera Decimal -> float es `a_float`.

## 3. Walk-forward (umbrales 1 y 2; minimo 6 ventanas)
- Ventanas de prueba (OOS) semestrales consecutivas, por calendario UTC:
  - Acciones: desde 2022-07-01. Hay 8 ventanas completas (hasta 2026-06-30) y una ventana parcial 2026-07-01 a 2026-12-01: 9 en total.
  - Crypto: desde 2020-01-01. Hay 13 ventanas completas y la misma ventana parcial final: 14 en total.
- Entrenamiento: los 24 meses previos a cada ventana OOS. En la primera ventana de acciones son ~23 meses, porque hay datos desde 2020-07-27.
- Seleccion: en cada entrenamiento se elige la configuracion de la rejilla con mayor Sharpe diario neto.
  - Si hay empate, gana la de menor indice en el orden de la rejilla.
  - Si ninguna tiene Sharpe > 0, la ventana queda **sin operar** (retorno 0, 0 operaciones).
- OOS: se usan los retornos diarios y las operaciones de la configuracion elegida dentro de la ventana OOS. Las ventanas se concatenan.
  - Una operacion cuenta en la ventana de su `t_entrada`.
  - Aproximacion declarada: las series salen de corridas de periodo completo, asi que el capital y el estado de riesgo no se reinician por ventana.
- **Corrida de cartera (0545 paso 3):** una corrida nueva del motor con el gestor de riesgo, en la que cada ventana OOS usa los parametros elegidos para ella. Sobre esa serie se repiten DSR, Monte Carlo y los umbrales 1 y 2.
- Umbral 1: neto OOS > 0 despues de costos. Umbral 2: >= 300 operaciones OOS.

## 4. DSR (umbral 3: >= 0.95)
- Formula de Bailey y Lopez de Prado (2014), sobre los retornos diarios OOS de la cartera:
  - SR **no anualizado** (diario).
  - Asimetria `scipy.stats.skew`.
  - Curtosis **total** `scipy.stats.kurtosis(fisher=False)`.
  - T = numero de dias.
  - SR0 = sqrt(V) * ((1 - gamma) * Phi^-1(1 - 1/N) + gamma * Phi^-1(1 - 1/(N e))), con gamma = 0.5772...
  - V = varianza de los SR diarios de las 12 configuraciones de la rejilla en el periodo completo.
  - Si N < 2, entonces SR0 = 0 (equivale a PSR).

## 5. PBO (umbral 4: < 0.5)
- CSCV con S = 16 bloques contiguos de igual tamano sobre la matriz (dias x 12 configuraciones), en el periodo completo de cada mercado. Los dias sobrantes se descartan del final.
- Se prueban las C(16,8) = 12870 particiones.
- En cada particion, la mejor configuracion dentro de muestra (por Sharpe) se ubica por rango relativo fuera de muestra, y se calcula lambda = logit(rango).
- PBO = fraccion de particiones con lambda <= 0.

## 6. Benjamini-Hochberg (informativo; no es un umbral de S9)
- Familia: las 12 configuraciones x 2 mercados = 24 pruebas.
- p-valor: prueba t de una cola sobre la media diaria > 0. FDR q = 0.05.
- Se informa cuantas sobreviven.

## 7. Monte Carlo (umbral 6: p95 del drawdown <= 10 %)
- 1000 replicas con semilla `SEMILLA` = 20261212.
- Principal: bootstrap estacionario por bloques (Politis-Romano) sobre los retornos diarios OOS de la cartera, con largo medio de bloque = ceil(T^(1/3)).
- Alternativa (se informa): remuestreo con reemplazo del orden de las operaciones OOS (PnL por operacion sobre el capital inicial).
- Se informan p50 y p95 del drawdown maximo. El umbral se juzga con la variante principal.
- Monte Carlo mide riesgo, no ganancia esperada.

## 8. Estabilidad (umbral 5)
- Con las 8 variaciones +-20 % de la seccion 1, el neto del periodo completo no cambia de signo respecto de la configuracion base.

## 9. Historial (umbral 7)
- SR_anual = SR diario OOS de la cartera x sqrt(252) en acciones y x sqrt(365) en crypto.
- T_base = 7.85 / SR_anual^2, que corresponde a alfa 5 % bilateral y potencia 80 %.
- T_ajustado = ((z_{1 - 0.05/(2N)} + z_{0.80}) / SR_anual)^2, aumentado por busqueda multiple (Bonferroni con N).
- Se cumple si los anos de datos disponibles del mercado son >= T_ajustado.
- Si SR_anual <= 0, el umbral no se cumple.

## 10. Regimenes (informativo, nota 0540 paso 4)
- Referencia: SPY en acciones y BTC/USDT en crypto, con cierres diarios.
- Cada dia se clasifica solo con datos hasta el cierre del dia anterior:
  - alcista: retorno de 126 dias > +10 %;
  - bajista: retorno de 126 dias < -10 %;
  - lateral: el resto.
- Ademas se marca **alta volatilidad** si la volatilidad de 20 dias supera el percentil 80 expansivo, calculado solo con el pasado.
- Se informa el PnL OOS y el numero de operaciones por regimen.

## 11. Referencia pasiva (nota 0550 paso 3)
- Comprar y mantener con pesos iguales la lista blanca del mercado, con rebalanceo diario sin costos (cota favorable a la referencia), mas SPY o BTC solos.
- Sobre los retornos diarios OOS se informan:
  - alfa anualizada y beta (MCO);
  - error de seguimiento anualizado;
  - ratio de informacion.

## 12. Decision
- Se aplican EXACTAMENTE los 7 umbrales de S9 a cada mercado. Cualquier incumplimiento significa **no aprobada**.
- Si algun umbral falla, no se ajusta nada para que pase. Se documenta en `04-Lecciones-Errores/` con estado `propuesta`.
- Salida: `reports/validacion-macd_tendencia_v1.md` (+ `.json`), nota del vault y ESTADO-FASES (05).
