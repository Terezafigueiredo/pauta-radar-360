"""Motor Opportunity Gap: classificações → agregação → cobertura → score → oportunidades pendentes."""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass

from app import audit
from app.gap import aggregate as agg
from app.gap.coverage import catalog_from_db, coverage
from app.gap.scoring import (DEFAULT_WEIGHTS, FORMULA, contributions, demand_factor, eligibility,
                             intent_factor, rank, score)

GAP_VERSION = "gap-v1"
MAX_EVIDENCE = 8


@dataclass
class _Provenance:
    name = "deterministico"
    model = GAP_VERSION
    mode: str = "real"


def select_evidence(mentions: list[agg.Mention], k: int = MAX_EVIDENCE) -> list[agg.Mention]:
    """Evidências distintas (texto e autor), priorizando intenção acionável e recência."""
    chosen, seen_text, seen_author = [], set(), set()
    for m in sorted(mentions, key=lambda m: (m.intencao not in agg.ACTIONABLE, -m.minute, m.comment_id)):
        if m.dedup_key in seen_text or m.author_hash in seen_author:
            continue
        chosen.append(m)
        seen_text.add(m.dedup_key)
        seen_author.add(m.author_hash)
        if len(chosen) == k:
            break
    return chosen


def distinct_evidence_count(mentions: list[agg.Mention]) -> int:
    return len(select_evidence(mentions, k=10_000))


def analyze(rows: list[dict], catalog: list[dict], until_minute: int,
            weights: dict[str, float] = DEFAULT_WEIGHTS) -> dict:
    """Cálculo puro (sem banco): devolve fatores, score e elegibilidade por tema."""
    mentions = agg.to_mentions(rows)
    topics = sorted({m.tema for m in mentions})
    authors_by_topic = {t: agg.authors([m for m in mentions if m.tema == t]) for t in topics}
    max_authors = max(authors_by_topic.values(), default=0)
    themes: dict[str, dict] = {}
    for t in topics:
        tm = [m for m in mentions if m.tema == t]
        g = agg.growth(tm, until_minute)
        cov = coverage(t, catalog)
        n_act = sum(m.intencao in agg.ACTIONABLE for m in tm)
        factors = {"demanda": demand_factor(authors_by_topic[t], max_authors), "crescimento": g["fator"],
                   "intencao": intent_factor(n_act, len(tm)), "cobertura": cov["cobertura"]}
        evidence = select_evidence(tm)
        reasons = eligibility(distinct_evidence_count(tm), authors_by_topic[t])
        themes[t] = {
            "fatores": factors,
            "score": score(factors, weights),
            "contribuicoes": contributions(factors, weights),
            "brutos": {"mencoes": len(tm), "autores": authors_by_topic[t], "max_autores_entre_temas": max_authors,
                       "mencoes_acionaveis": n_act, "crescimento": g},
            "cobertura": cov,
            "evidencias": [m.comment_id for m in evidence],
            "elegivel": not reasons,
            "motivos_inelegibilidade": reasons,
            "subtemas": sorted({m.subtema for m in tm if m.subtema})[:12],
        }
    eligible = {t: themes[t]["fatores"] for t in themes if themes[t]["elegivel"]}
    order = rank(eligible, weights)
    for i, t in enumerate(order, 1):
        themes[t]["rank"] = i
    return {"until_minute": until_minute, "pesos": weights, "formula": FORMULA,
            "volumes": agg.volumes(rows), "series": agg.series(mentions, until_minute),
            "temas": themes, "ranking": order}


def run_gap(conn: sqlite3.Connection, classify_run_id: str, match_id: str, until_minute: int,
            weights: dict[str, float] = DEFAULT_WEIGHTS) -> tuple[str, dict]:
    mode = conn.execute("SELECT mode FROM pipeline_runs WHERE id=?", (classify_run_id,)).fetchone()
    if mode is None:
        raise ValueError(f"execução de classificação inexistente: {classify_run_id}")
    rows = agg.load_rows(conn, classify_run_id, match_id, until_minute)
    result = analyze(rows, catalog_from_db(conn), until_minute, weights)
    prov = _Provenance(mode=mode[0])
    run_id = audit.start_run(conn, "gap", prov.name, prov.model, prov.mode, GAP_VERSION, len(rows))
    now = audit.now_iso()
    for t, d in result["temas"].items():
        cur = conn.execute(
            """INSERT INTO opportunities(pipeline_run_id, classify_run_id, match_id, until_minute, topic, rank,
               eligible, ineligibility_reasons, priority_score, factors_json, coverage_json,
               evidence_comment_ids, mode, status, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,'pendente',?)""",
            (run_id, classify_run_id, match_id, until_minute, t, d.get("rank"), int(d["elegivel"]),
             json.dumps(d["motivos_inelegibilidade"], ensure_ascii=False), d["score"],
             json.dumps({"fatores": d["fatores"], "contribuicoes": d["contribuicoes"], "brutos": d["brutos"],
                         "pesos": weights, "formula": FORMULA, "subtemas": d["subtemas"]}, ensure_ascii=False),
             json.dumps(d["cobertura"], ensure_ascii=False), json.dumps(d["evidencias"]), prov.mode, now))
        d["opportunity_id"] = int(cur.lastrowid)
    conn.commit()
    audit.finish_run(conn, run_id, "ok")
    return run_id, result


def explain(theme: str, d: dict) -> str:
    """Explicação em linguagem natural (determinística) da posição do tema."""
    f, c, b = d["fatores"], d["contribuicoes"], d["brutos"]
    g = b["crescimento"]
    if not d["elegivel"]:
        return f"{theme}: fora do ranking — " + "; ".join(d["motivos_inelegibilidade"]) + "."
    top = max(c, key=c.get)
    rel = "sem base anterior (divisão por zero evitada)" if g["relativo"] is None else f"{g['relativo']:+.0%}"
    return (f"#{d['rank']} {theme} — score {d['score']}. Demanda {f['demanda']} ({b['autores']} autores), "
            f"crescimento {f['crescimento']} (recente {g['recente']} × anterior {g['anterior']}, relativo {rel}, "
            f"status {g['status']}), intenção {f['intencao']} ({b['mencoes_acionaveis']}/{b['mencoes']} acionáveis), "
            f"cobertura {f['cobertura']} ({len(d['cobertura']['itens'])} itens no catálogo fictício). "
            f"Maior contribuição: {top} ({c[top]} pontos).")
