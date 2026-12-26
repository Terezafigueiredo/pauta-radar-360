"""Opportunity Gap Score, elegibilidade e análise de sensibilidade.

Score = 0,25 × demanda + 0,25 × crescimento + 0,20 × intenção + 0,30 × (100 − cobertura)
Todos os fatores em 0–100; o score também fica em 0–100.

  demanda     = 100 × autores_do_tema / maior número de autores entre os temas analisados
  crescimento = ver app.gap.aggregate.growth (janela recente × anterior, suavizado)
  intenção    = 100 × fração das menções do tema com intenção acionável
                (dúvida, pedido de conteúdo ou interesse comercial)
  cobertura   = ver app.gap.coverage
Os pesos são HIPÓTESES de produto (definidas antes de ver os resultados).
"""
from __future__ import annotations

from itertools import combinations

DEFAULT_WEIGHTS = {"demanda": 0.25, "crescimento": 0.25, "intencao": 0.20, "lacuna": 0.30}
MIN_EVIDENCES = 3        # evidências distintas (texto e autor distintos) e relevantes
MIN_AUTHORS = 3

FORMULA = "Score = 0,25×demanda + 0,25×crescimento + 0,20×intenção + 0,30×(100 − cobertura)"


def _clip(x: float) -> float:
    return max(0.0, min(100.0, x))


def demand_factor(theme_authors: int, max_authors: int) -> float:
    return round(_clip(100.0 * theme_authors / max_authors), 1) if max_authors > 0 else 0.0


def intent_factor(n_actionable: int, n_total: int) -> float:
    return round(_clip(100.0 * n_actionable / n_total), 1) if n_total > 0 else 0.0


def score(factors: dict[str, float], weights: dict[str, float] = DEFAULT_WEIGHTS) -> float:
    """factors: demanda, crescimento, intencao, cobertura (todos 0–100)."""
    parts = {
        "demanda": _clip(factors["demanda"]),
        "crescimento": _clip(factors["crescimento"]),
        "intencao": _clip(factors["intencao"]),
        "lacuna": 100.0 - _clip(factors["cobertura"]),
    }
    return round(_clip(sum(weights[k] * parts[k] for k in parts)), 1)


def contributions(factors: dict[str, float], weights: dict[str, float] = DEFAULT_WEIGHTS) -> dict[str, float]:
    lac = 100.0 - _clip(factors["cobertura"])
    return {"demanda": round(weights["demanda"] * _clip(factors["demanda"]), 1),
            "crescimento": round(weights["crescimento"] * _clip(factors["crescimento"]), 1),
            "intencao": round(weights["intencao"] * _clip(factors["intencao"]), 1),
            "lacuna": round(weights["lacuna"] * lac, 1)}


def eligibility(n_distinct_evidence: int, n_authors: int) -> list[str]:
    reasons = []
    if n_distinct_evidence < MIN_EVIDENCES:
        reasons.append(f"evidências distintas insuficientes ({n_distinct_evidence} < {MIN_EVIDENCES})")
    if n_authors < MIN_AUTHORS:
        reasons.append(f"autoras(es) distintas(os) insuficientes ({n_authors} < {MIN_AUTHORS})")
    return reasons


def rank(themes: dict[str, dict], weights: dict[str, float] = DEFAULT_WEIGHTS) -> list[str]:
    """Ordena temas elegíveis por score (desempate: demanda, depois nome)."""
    return sorted(themes, key=lambda t: (-score(themes[t], weights), -themes[t]["demanda"], t))


def kendall_tau(a: list[str], b: list[str]) -> float:
    """Correlação de Kendall entre dois rankings dos mesmos itens (1 = idênticos)."""
    if len(a) < 2:
        return 1.0
    pos_b = {x: i for i, x in enumerate(b)}
    conc = disc = 0
    for x, y in combinations(a, 2):     # em `a`, x vem antes de y
        if pos_b[x] < pos_b[y]:
            conc += 1
        else:
            disc += 1
    return round((conc - disc) / (conc + disc), 3)


def perturb(weights: dict[str, float], key: str, delta: float) -> dict[str, float] | None:
    """Altera um peso em `delta` e redistribui o restante proporcionalmente (soma = 1)."""
    new_w = weights[key] + delta
    if not 0.0 <= new_w <= 1.0:
        return None
    rest_old = 1.0 - weights[key]
    scale = (1.0 - new_w) / rest_old if rest_old > 0 else 0.0
    return {k: (new_w if k == key else v * scale) for k, v in weights.items()}


def sensitivity(themes: dict[str, dict], base: dict[str, float] = DEFAULT_WEIGHTS,
                deltas: tuple[float, ...] = (-0.10, -0.05, 0.05, 0.10)) -> dict:
    base_rank = rank(themes, base)
    variations = []
    for key in base:
        for d in deltas:
            w = perturb(base, key, d)
            if w is None:
                continue
            r = rank(themes, w)
            variations.append({"peso_alterado": key, "delta_pp": round(d * 100), "pesos": {k: round(v, 3) for k, v in w.items()},
                               "ranking": r, "kendall_tau": kendall_tau(base_rank, r),
                               "top1_igual": r[:1] == base_rank[:1],
                               "top3_mesmo_conjunto": set(r[:3]) == set(base_rank[:3])})
    alternatives = {}
    for name, w in {"somente_popularidade": {"demanda": 1.0, "crescimento": 0.0, "intencao": 0.0, "lacuna": 0.0},
                    "pesos_iguais": {"demanda": 0.25, "crescimento": 0.25, "intencao": 0.25, "lacuna": 0.25},
                    "sem_lacuna": perturb(base, "lacuna", -base["lacuna"])}.items():
        r = rank(themes, w)
        alternatives[name] = {"pesos": {k: round(v, 3) for k, v in w.items()}, "ranking": r,
                              "scores": {t: score(themes[t], w) for t in r},
                              "kendall_tau_vs_base": kendall_tau(base_rank, r)}
    n = len(variations)
    return {
        "ranking_base": base_rank,
        "variacoes": variations,
        "resumo": {
            "n_variacoes": n,
            "top1_estavel_pct": round(100 * sum(v["top1_igual"] for v in variations) / n, 1) if n else None,
            "top3_estavel_pct": round(100 * sum(v["top3_mesmo_conjunto"] for v in variations) / n, 1) if n else None,
            "kendall_tau_min": min((v["kendall_tau"] for v in variations), default=None),
            "kendall_tau_medio": round(sum(v["kendall_tau"] for v in variations) / n, 3) if n else None,
        },
        "alternativas": alternatives,
    }
