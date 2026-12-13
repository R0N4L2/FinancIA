# Ciclo de mejora (supervisado)

"Que el modelo vaya mejorando" aqui **no** significa que la IA se reescriba sola ni que reentrene sus pesos. Significa que el **sistema** mejora con un ciclo de investigacion con controles estadisticos y aprobacion humana. Los archivos `.md` son instrucciones, no un modelo entrenado.

## El ciclo
```
1. Hipotesis        (vault: 01-Estrategias/candidatas-futuras.md)
      ↓
2. Enmienda         (borrador del dueno o del modelo; el escéptico la revisa sin contexto previo)
      ↓  el dueno aprueba
3. Protocolo en git (rejilla, ventanas y umbrales declarados ANTES de correr)
      ↓
4. Backtest + validacion  (walk-forward, DSR con N = todos los intentos, PBO-CSCV,
      ↓                    Monte Carlo, estabilidad ±20 %, historial T, regimenes)
5. Auditoria del escéptico (anticipacion, costos, sobreajuste, desvios del protocolo)
      ↓
6. Decision del dueno: ¿cumple los 7 umbrales? -> a estrategias_aprobadas.txt -> paper
      ↓
7. Paper durante meses: el unico test con datos nunca vistos
      ↓
8. Lecciones (estado: propuesta) -> el dueno las acepta -> informan la proxima hipotesis
```

## Por que asi
- **Sobreajuste:** si un modelo prueba miles de variantes, alguna siempre "gana" por azar. Por eso cada intento se registra en `research/experiments.jsonl` y el Deflated Sharpe Ratio castiga el numero de intentos.
- **Trampa con el protocolo:** si las reglas del examen se pudieran cambiar despues de ver el resultado, cualquier estrategia pasaria. Por eso el protocolo se confirma en git antes de correr.
- **Autoengano del modelo:** el mismo modelo que diseno una estrategia tiende a defenderla. Por eso la revisa un auditor sin el contexto previo.
- **Reglas que se erosionan:** si las lecciones pudieran editar las reglas, en pocas iteraciones no quedarian limites. Por eso las lecciones son propuestas y las reglas solo las cambia el dueno.

## Que puede mejorar un modelo nuevo o mas capaz
- Mejores hipotesis, codigo mas limpio, mas pruebas, informes mas claros y deteccion de errores.
- **No puede** cambiar los umbrales, los limites, el modo ni la decision final. Un modelo mejor hace el mismo examen; no se lo salta.

## Aprendizaje automatico y aprendizaje por refuerzo
- Estan prohibidos en el contrato inicial (equipo sin GPU y riesgo alto de sobreajuste).
- Si el dueno los aprueba por enmienda (fases 08-09), pasan por el mismo ciclo: protocolo en git, validacion estricta y paper.
- Un agente que "sobrevive si gana dinero" tiende a esconder riesgos de cola (por ejemplo, martingalas); por eso aqui la supervivencia la imponen los limites fijos, no un premio.
