"""Modelos de riesgo y cartera que no caben bien en SQL: GARCH, Monte Carlo VaR, HRP y mínima varianza.

El VaR/CVaR histórico y paramétrico, la volatilidad móvil, el drawdown y las correlaciones se calculan
directamente en PostgreSQL (db/schema.sql). Aquí va lo que necesita un optimizador o simulación.
"""
import warnings

import numpy as np
import pandas as pd
from arch import arch_model
from pypfopt import EfficientFrontier, risk_models


def log_returns(closes: pd.DataFrame) -> pd.DataFrame:
    return np.log(closes / closes.shift(1)).dropna(how="any")


def garch_fit(r: pd.Series) -> tuple[float, pd.Series]:
    """GARCH(1,1) con t de Student. Devuelve la volatilidad diaria prevista para mañana
    y los residuos estandarizados (se usan en la simulación)."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        res = arch_model(r * 100, vol="GARCH", p=1, q=1, dist="t", mean="Constant").fit(disp="off")
    sigma_next = float(np.sqrt(res.forecast(horizon=1).variance.iloc[-1, 0])) / 100
    std_resid = (res.resid / res.conditional_volatility).dropna()
    return sigma_next, std_resid


def monte_carlo_var(returns: pd.DataFrame, weights: dict[str, float], horizon_days: int = 1,
                    simulations: int = 20000, seed: int = 7) -> dict:
    """Simulación histórica filtrada: se remuestrean días completos de residuos (mantiene la correlación
    y las colas gordas) y se escalan con la volatilidad GARCH actual de cada activo."""
    rng = np.random.default_rng(seed)
    symbols = list(weights)
    sigmas, resid = {}, {}
    for s in symbols:
        sigmas[s], resid[s] = garch_fit(returns[s])
    z = pd.DataFrame(resid).dropna().to_numpy()            # días x activos
    sig = np.array([sigmas[s] for s in symbols])
    w = np.array([weights[s] for s in symbols])

    idx = rng.integers(0, len(z), size=(simulations, horizon_days))
    sim_log = (z[idx] * sig).sum(axis=1)                    # suma de retornos log en el horizonte
    port = (np.exp(sim_log) - 1) @ w
    q05, q01 = np.quantile(port, [0.05, 0.01])
    return {"var95": float(-q05), "var99": float(-q01), "cvar95": float(-port[port <= q05].mean()),
            "garch_sigma_daily": {s: round(v, 5) for s, v in sigmas.items()}}


def hrp_weights(rets: pd.DataFrame) -> dict[str, float]:
    """Hierarchical Risk Parity (López de Prado, 2016): agrupa activos parecidos y reparte
    el riesgo entre grupos, sin invertir la matriz de covarianza."""
    from scipy.cluster.hierarchy import leaves_list, linkage
    from scipy.spatial.distance import squareform

    cov, corr = rets.cov(), rets.corr()
    dist = np.sqrt(((1 - corr) / 2).clip(lower=0))
    order = list(corr.index[leaves_list(linkage(squareform(dist.to_numpy(), checks=False), "single"))])

    def cluster_var(items: list[str]) -> float:
        c = cov.loc[items, items]
        ivp = 1 / np.diag(c)
        ivp /= ivp.sum()
        return float(ivp @ c.to_numpy() @ ivp)

    w = pd.Series(1.0, index=order)
    clusters = [order]
    while clusters:
        clusters = [c[i:j] for c in clusters for i, j in ((0, len(c) // 2), (len(c) // 2, len(c))) if len(c) > 1]
        for k in range(0, len(clusters), 2):
            left, right = clusters[k], clusters[k + 1]
            vl, vr = cluster_var(left), cluster_var(right)
            alpha = 1 - vl / (vl + vr)
            w[left] *= alpha
            w[right] *= 1 - alpha
    return w.to_dict()


def portfolio_weights(closes: pd.DataFrame, max_weight: float = 0.40) -> dict[str, dict[str, float]]:
    rets = closes.pct_change().dropna()
    inv = 1 / rets.std()
    out = {"inverse_vol": (inv / inv.sum()).to_dict()}

    out["hrp"] = hrp_weights(rets)

    cov = risk_models.CovarianceShrinkage(closes, frequency=365).ledoit_wolf()
    ef = EfficientFrontier(None, cov, weight_bounds=(0, max_weight))
    ef.min_volatility()
    out["min_variance"] = dict(ef.clean_weights())
    return {m: {s: float(v) for s, v in w.items()} for m, w in out.items()}
