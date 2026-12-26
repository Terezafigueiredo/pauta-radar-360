"""Aprovação humana: pendente → aprovada | rejeitada. Histórico imutável.

Regras (aplicadas aqui E por gatilhos no banco):
- toda oportunidade nasce pendente;
- só oportunidades pendentes recebem decisão (uma única vez);
- aprovar exige oportunidade elegível e recomendação válida;
- justificativa e identificação de quem decidiu são obrigatórias;
- nenhuma decisão publica conteúdo: aprovar significa "seguir para produção editorial".
"""
from __future__ import annotations

import sqlite3

from app.audit import now_iso

DECISIONS = {"aprovada", "rejeitada"}
MIN_JUSTIFICATION = 10


class DecisionError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


def decide(conn: sqlite3.Connection, opp_id: int, decision: str, reviewer: str, justification: str) -> dict:
    decision = (decision or "").strip().lower()
    reviewer = (reviewer or "").strip()
    justification = (justification or "").strip()
    if decision not in DECISIONS:
        raise DecisionError(422, "decisão deve ser 'aprovada' ou 'rejeitada'")
    if not reviewer or len(reviewer) > 80:
        raise DecisionError(422, "identifique quem decidiu (até 80 caracteres)")
    if len(justification) < MIN_JUSTIFICATION:
        raise DecisionError(422, f"justificativa obrigatória (mínimo {MIN_JUSTIFICATION} caracteres)")
    opp = conn.execute("SELECT status, eligible, recommendation_json FROM opportunities WHERE id=?",
                       (opp_id,)).fetchone()
    if opp is None:
        raise DecisionError(404, "oportunidade inexistente")
    if opp["status"] != "pendente":
        raise DecisionError(409, f"oportunidade já decidida ({opp['status']}); decisões são imutáveis")
    if decision == "aprovada" and not opp["eligible"]:
        raise DecisionError(409, "oportunidade inelegível não pode ser aprovada")
    if decision == "aprovada" and not opp["recommendation_json"]:
        raise DecisionError(409, "gere e revise a recomendação antes de aprovar")
    ts = now_iso()
    try:
        with conn:  # transação: decisão + status juntos
            cur = conn.execute(
                "INSERT INTO decisions(opportunity_id, decision, reviewer, justification, decided_at)"
                " VALUES (?,?,?,?,?)", (opp_id, decision, reviewer, justification, ts))
            conn.execute("UPDATE opportunities SET status=? WHERE id=?", (decision, opp_id))
    except sqlite3.IntegrityError as exc:  # gatilhos do banco
        raise DecisionError(409, str(exc)) from exc
    return {"decision_id": int(cur.lastrowid), "opportunity_id": opp_id, "status": decision,
            "reviewer": reviewer, "justification": justification, "decided_at": ts,
            "publicacao_automatica": False}


def history(conn: sqlite3.Connection, opp_id: int) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT * FROM decisions WHERE opportunity_id=? ORDER BY id", (opp_id,))]
