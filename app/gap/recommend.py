"""Recomendações por IA a partir de uma oportunidade elegível.

O modelo recebe SOMENTE: tema, fatores calculados, cobertura no catálogo fictício e as
evidências autorizadas (comentários já sanitizados). A saída é validada contra o schema,
os IDs autorizados, a regra comercial e o filtro de promessas quantitativas.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass

from app import audit
from app.ai.base import LLMProvider, ProviderUnavailable
from app.ai.prompts import RECOMMEND_PROMPT_VERSION, build_recommend_correction
from app.schemas import Recommendation, RecommendationValidationError, validate_recommendation

MAX_ATTEMPTS = 2


class RecommendationError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


@dataclass
class RecommendationOutcome:
    opportunity_id: int
    recommendation: Recommendation | None
    attempts: int
    ai_run_ids: list[int]
    errors: list[str]
    latency_ms_total: int
    context: dict


def build_context(conn: sqlite3.Connection, opp_id: int) -> tuple[dict, dict]:
    opp = conn.execute("SELECT * FROM opportunities WHERE id=?", (opp_id,)).fetchone()
    if opp is None:
        raise RecommendationError(404, "oportunidade inexistente")
    opp = dict(opp)
    factors = json.loads(opp["factors_json"])
    cov = json.loads(opp["coverage_json"])
    ev_ids = json.loads(opp["evidence_comment_ids"])
    marks = ",".join("?" * len(ev_ids))
    rows = conn.execute(
        f"""SELECT c.id, c.minute, c.text_sanitized, k.intencao FROM comments c
            JOIN classifications k ON k.comment_id=c.id AND k.pipeline_run_id=?
            WHERE c.id IN ({marks}) ORDER BY c.minute""", (opp["classify_run_id"], *ev_ids)).fetchall()
    evidences = [{"id": r["id"], "minuto": r["minute"], "intencao": r["intencao"], "texto": r["text_sanitized"]}
                 for r in rows]
    g = factors["brutos"]["crescimento"]
    context = {
        "tema": opp["topic"],
        "score": opp["priority_score"],
        "posicao_no_ranking": opp["rank"],
        "minuto_da_analise": opp["until_minute"],
        "fatores_em_pontos_0_a_100_nao_percentuais": factors["fatores"],
        "formula": factors["formula"],
        "dados_brutos": {"autores_distintos": factors["brutos"]["autores"], "mencoes": factors["brutos"]["mencoes"],
                         "mencoes_acionaveis": factors["brutos"]["mencoes_acionaveis"],
                         "crescimento": {"janela_min": g["janela_min"], "recente": g["recente"],
                                         "anterior": g["anterior"], "status": g["status"]}},
        "subtemas_identificados": factors.get("subtemas", []),
        "cobertura_catalogo_ficticio": {"valor": cov["cobertura"],
                                        "itens": [i["titulo"] for i in cov["itens"]], "aviso": cov["aviso"]},
        "evidencias": evidences,
        "evidencias_com_interesse_comercial": sum(e["intencao"] == "interesse_comercial" for e in evidences),
    }
    return opp, context


def generate(conn: sqlite3.Connection, provider: LLMProvider, opp_id: int,
             run_id: str | None = None) -> RecommendationOutcome:
    opp, context = build_context(conn, opp_id)
    if opp["status"] != "pendente":
        raise RecommendationError(409, "oportunidade já decidida; recomendação congelada")
    if not opp["eligible"]:
        raise RecommendationError(409, "oportunidade inelegível: " + opp["ineligibility_reasons"])
    authorized = {e["id"] for e in context["evidencias"]}
    commercial = {e["id"] for e in context["evidencias"] if e["intencao"] == "interesse_comercial"}
    own_run = run_id is None
    if own_run:
        run_id = audit.start_run(conn, "recommend", provider.name, provider.model, provider.mode,
                                 RECOMMEND_PROMPT_VERSION, 1)
    out = RecommendationOutcome(opp_id, None, 0, [], [], 0, context)
    correction = previous = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        out.attempts = attempt
        try:
            resp = provider.recommend(context, correction=correction, previous_raw=previous)
        except ProviderUnavailable as exc:
            out.ai_run_ids.append(audit.log_ai_call(
                conn, run_id=run_id, kind="recommend", provider=provider, prompt_version=RECOMMEND_PROMPT_VERSION,
                attempt=attempt, input_obj=context, raw=None, valid=False, error=str(exc), latency_ms=None, meta=None))
            if own_run:
                audit.finish_run(conn, run_id, "failed")
            raise RecommendationError(503, str(exc)) from exc
        out.latency_ms_total += resp.latency_ms
        try:
            rec = validate_recommendation(resp.raw, tema=opp["topic"], authorized_ids=authorized,
                                          commercial_ids=commercial)
        except RecommendationValidationError as exc:
            out.errors.append(str(exc)[:500])
            out.ai_run_ids.append(audit.log_ai_call(
                conn, run_id=run_id, kind="recommend", provider=provider, prompt_version=RECOMMEND_PROMPT_VERSION,
                attempt=attempt, input_obj=context, raw=resp.raw, valid=False, error=str(exc)[:2000],
                latency_ms=resp.latency_ms, meta=resp.meta))
            correction, previous = build_recommend_correction(str(exc)), resp.raw
            continue
        ai_run_id = audit.log_ai_call(
            conn, run_id=run_id, kind="recommend", provider=provider, prompt_version=RECOMMEND_PROMPT_VERSION,
            attempt=attempt, input_obj=context, raw=resp.raw, valid=True, error=None,
            latency_ms=resp.latency_ms, meta=resp.meta)
        out.ai_run_ids.append(ai_run_id)
        out.recommendation = rec
        conn.execute("UPDATE opportunities SET recommendation_json=?, recommendation_ai_run_id=? WHERE id=?",
                     (rec.model_dump_json(), ai_run_id, opp_id))
        conn.commit()
        break
    if own_run:
        audit.finish_run(conn, run_id, "ok" if out.recommendation else "invalid")
    if out.recommendation is None:
        raise RecommendationError(422, "recomendação rejeitada pela validação: " + " | ".join(out.errors))
    return out
