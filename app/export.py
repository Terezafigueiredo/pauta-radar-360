"""Pacote de evidências de uma execução do motor Gap (rastreável até os comentários)."""
from __future__ import annotations

import json
import sqlite3

from app.gap.coverage import DISCLAIMER
from app.gap.scoring import FORMULA


def opportunity_view(conn: sqlite3.Connection, row: sqlite3.Row | dict) -> dict:
    o = dict(row)
    factors = json.loads(o.pop("factors_json"))
    rec = o.pop("recommendation_json")
    return {**o, "eligible": bool(o["eligible"]),
            "ineligibility_reasons": json.loads(o["ineligibility_reasons"]),
            "fatores": factors["fatores"], "contribuicoes": factors["contribuicoes"], "brutos": factors["brutos"],
            "pesos": factors["pesos"], "formula": factors["formula"], "subtemas": factors.get("subtemas", []),
            "coverage": json.loads(o.pop("coverage_json")),
            "evidence_comment_ids": json.loads(o["evidence_comment_ids"]),
            "recommendation": json.loads(rec) if rec else None}


def evidence_rows(conn: sqlite3.Connection, opp_id: int) -> list[dict]:
    opp = conn.execute("SELECT classify_run_id, evidence_comment_ids FROM opportunities WHERE id=?",
                       (opp_id,)).fetchone()
    if opp is None:
        return []
    ids = json.loads(opp["evidence_comment_ids"])
    marks = ",".join("?" * len(ids)) or "''"
    return [dict(r) for r in conn.execute(
        f"""SELECT c.id, c.minute, c.text_sanitized AS texto, k.tema, k.subtema, k.intencao, k.sentimento,
                   k.confianca, k.ai_run_id AS classificacao_ai_run_id, c.is_synthetic
            FROM comments c JOIN classifications k ON k.comment_id=c.id AND k.pipeline_run_id=?
            WHERE c.id IN ({marks}) ORDER BY c.minute""", (opp["classify_run_id"], *ids))]


def bundle(conn: sqlite3.Connection, gap_run_id: str) -> dict:
    run = conn.execute("SELECT * FROM pipeline_runs WHERE id=? AND kind='gap'", (gap_run_id,)).fetchone()
    if run is None:
        raise KeyError(gap_run_id)
    opps = [opportunity_view(conn, r) for r in conn.execute(
        "SELECT * FROM opportunities WHERE pipeline_run_id=? ORDER BY eligible DESC, rank, priority_score DESC",
        (gap_run_id,))]
    rec_runs = sorted({o["recommendation_ai_run_id"] for o in opps if o["recommendation_ai_run_id"]})
    ai_calls = [dict(r) for r in conn.execute(
        f"SELECT id, pipeline_run_id, kind, provider, model, mode, prompt_version, attempt, valid, error, "
        f"latency_ms, raw_output FROM ai_runs WHERE id IN ({','.join('?' * len(rec_runs)) or 'NULL'})", rec_runs)]
    return {
        "aviso": "DADOS FICTÍCIOS — protótipo Pauta Radar 360. " + DISCLAIMER,
        "execucao_gap": dict(run),
        "formula": FORMULA,
        "oportunidades": [{**o, "evidencias": evidence_rows(conn, o["id"]),
                           "decisoes": [dict(d) for d in conn.execute(
                               "SELECT * FROM decisions WHERE opportunity_id=? ORDER BY id", (o["id"],))]}
                          for o in opps],
        "chamadas_ia_recomendacao_validas": ai_calls,
    }
