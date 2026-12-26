"""API local do Pauta Radar 360 (somente loopback).

Execute com: uv run python scripts/serve.py   (escuta apenas em 127.0.0.1)
"""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.ai.base import ProviderUnavailable, get_provider
from app.ai.guard import sanitize
from app.approval import DecisionError, decide, history
from app.briefing import briefing_markdown
from app.config import settings
from app.db import connect
from app.export import bundle, evidence_rows, opportunity_view
from app.gap import aggregate as agg
from app.gap.coverage import catalog_from_db
from app.gap.engine import analyze, explain, run_gap
from app.gap.recommend import RecommendationError, generate
from app.legacy import legacy_view
from app.radar.cleaning import basic_normalize, normalize
from app.radar.classify import classify_texts, finish_run, start_run

LOCAL_CLIENTS = {"127.0.0.1", "::1", "localhost", "testclient"}

app = FastAPI(title="Pauta Radar 360 — API local", version="0.2.0",
              description="Protótipo com DADOS FICTÍCIOS. Nada é publicado automaticamente.")


@app.middleware("http")
async def only_loopback(request: Request, call_next):
    host = request.client.host if request.client else None
    if host not in LOCAL_CLIENTS:
        return JSONResponse({"detail": "acesso permitido apenas localmente"}, status_code=403)
    return await call_next(request)


def get_db() -> Iterator[sqlite3.Connection]:
    conn = connect(settings.db_path)
    try:
        yield conn
    finally:
        conn.close()


def _latest_run(conn: sqlite3.Connection, kind: str) -> str:
    r = conn.execute("SELECT id FROM pipeline_runs WHERE kind=? AND status IN ('ok','partial') "
                     "ORDER BY started_at DESC, rowid DESC LIMIT 1", (kind,)).fetchone()  # rowid: desempata execuções no mesmo segundo
    if r is None:
        raise HTTPException(404, f"nenhuma execução '{kind}' encontrada")
    return r[0]


def _match(conn: sqlite3.Connection, match_id: str) -> dict:
    r = conn.execute("SELECT * FROM matches WHERE id=?", (match_id,)).fetchone()
    if r is None:
        raise HTTPException(404, "evento inexistente")
    return dict(r)


# ----------------------------------------------------------------- saúde / eventos
@app.get("/api/health")
def health(provider: str = "ollama"):
    try:
        ok, msg = get_provider(provider).health()
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"app": "ok", "provedor": provider, "provedor_ok": ok, "detalhe": msg}


@app.get("/api/events")
def events(conn=Depends(get_db)):
    return [{**dict(r), "aviso": "FICTÍCIO"} for r in conn.execute(
        "SELECT m.*, (SELECT COUNT(*) FROM comments c WHERE c.match_id=m.id) AS comentarios FROM matches m")]


@app.get("/api/events/{match_id}/comments")
def comments(match_id: str, until_minute: int = Query(95, ge=0, le=200), classify_run_id: str | None = None,
             limit: int = Query(500, ge=1, le=5000), conn=Depends(get_db)):
    _match(conn, match_id)
    run = classify_run_id or _latest_run(conn, "classify")
    rows = agg.load_rows(conn, run, match_id, until_minute)[:limit]
    return {"classify_run_id": run, "itens": [{**r, "elegivel_para_demanda": agg.is_eligible(r)} for r in rows]}


@app.get("/api/events/{match_id}/indicators")
def indicators(match_id: str, until_minute: int = Query(95, ge=0, le=200), classify_run_id: str | None = None,
               conn=Depends(get_db)):
    _match(conn, match_id)
    run = classify_run_id or _latest_run(conn, "classify")
    rows = agg.load_rows(conn, run, match_id, until_minute)
    return {"classify_run_id": run, "until_minute": until_minute, "volumes": agg.volumes(rows)}


@app.get("/api/events/{match_id}/trends")
def trends(match_id: str, until_minute: int = Query(95, ge=0, le=200), classify_run_id: str | None = None,
           conn=Depends(get_db)):
    """Cálculo ao vivo (não persiste): séries, fatores e ranking até o minuto pedido."""
    _match(conn, match_id)
    run = classify_run_id or _latest_run(conn, "classify")
    res = analyze(agg.load_rows(conn, run, match_id, until_minute), catalog_from_db(conn), until_minute)
    return {"classify_run_id": run, **res,
            "explicacoes": {t: explain(t, d) for t, d in res["temas"].items()}}


# ----------------------------------------------------------------- catálogo
@app.get("/api/catalog")
def catalog(conn=Depends(get_db)):
    return {"aviso": "CATÁLOGO FICTÍCIO", "itens": catalog_from_db(conn)}


# ----------------------------------------------------------------- motor gap / oportunidades
class GapRunIn(BaseModel):
    match_id: str = "partida-demo-01"
    until_minute: int = Field(95, ge=0, le=200)
    classify_run_id: str | None = None


@app.post("/api/gap/run", status_code=201)
def gap_run(body: GapRunIn, conn=Depends(get_db)):
    _match(conn, body.match_id)
    run = body.classify_run_id or _latest_run(conn, "classify")
    gap_id, res = run_gap(conn, run, body.match_id, body.until_minute)
    return {"gap_run_id": gap_id, "ranking": res["ranking"]}


@app.get("/api/opportunities")
def opportunities(gap_run_id: str | None = None, conn=Depends(get_db)):
    run = gap_run_id or _latest_run(conn, "gap")
    rows = conn.execute("SELECT * FROM opportunities WHERE pipeline_run_id=? "
                        "ORDER BY eligible DESC, rank, priority_score DESC", (run,)).fetchall()
    return {"gap_run_id": run, "itens": [opportunity_view(conn, r) for r in rows]}


def _opp(conn, opp_id: int) -> dict:
    r = conn.execute("SELECT * FROM opportunities WHERE id=?", (opp_id,)).fetchone()
    if r is None:
        raise HTTPException(404, "oportunidade inexistente")
    return opportunity_view(conn, r)


@app.get("/api/opportunities/{opp_id}")
def opportunity(opp_id: int, conn=Depends(get_db)):
    return {**_opp(conn, opp_id), "decisoes": history(conn, opp_id)}


@app.get("/api/opportunities/{opp_id}/evidence")
def opportunity_evidence(opp_id: int, conn=Depends(get_db)):
    _opp(conn, opp_id)
    return {"opportunity_id": opp_id, "aviso": "DADOS FICTÍCIOS", "evidencias": evidence_rows(conn, opp_id)}


@app.post("/api/opportunities/{opp_id}/recommendation", status_code=201)
def opportunity_recommendation(opp_id: int, provider: str = Query("ollama", pattern="^(ollama|simulated)$"),
                               conn=Depends(get_db)):
    """Gera a recomendação. O provedor é escolhido explicitamente: sem fallback automático."""
    try:
        out = generate(conn, get_provider(provider), opp_id)
    except RecommendationError as exc:
        raise HTTPException(exc.code, str(exc)) from exc
    return {"opportunity_id": opp_id, "mode": get_provider(provider).mode, "tentativas": out.attempts,
            "ai_run_ids": out.ai_run_ids, "recomendacao": json.loads(out.recommendation.model_dump_json())}


class DecisionIn(BaseModel):
    # Tamanhos mínimos ficam em app.approval.decide (mensagens em PT-BR para a interface).
    decisao: str = Field(max_length=20)
    responsavel: str = Field(max_length=200)
    justificativa: str = Field(max_length=2000)


@app.post("/api/opportunities/{opp_id}/decision", status_code=201)
def opportunity_decision(opp_id: int, body: DecisionIn, conn=Depends(get_db)):
    try:
        return decide(conn, opp_id, body.decisao, body.responsavel, body.justificativa)
    except DecisionError as exc:
        raise HTTPException(exc.code, str(exc)) from exc


@app.get("/api/opportunities/{opp_id}/decisions")
def opportunity_decisions(opp_id: int, conn=Depends(get_db)):
    _opp(conn, opp_id)
    return history(conn, opp_id)


@app.get("/api/opportunities/{opp_id}/briefing.md")
def opportunity_briefing(opp_id: int, conn=Depends(get_db)):
    """Briefing estratégico em Markdown (download). Só lê o banco: não chama IA nem publica nada."""
    try:
        text = briefing_markdown(conn, opp_id)
    except KeyError as exc:
        raise HTTPException(404, "oportunidade inexistente") from exc
    topic = conn.execute("SELECT topic FROM opportunities WHERE id=?", (opp_id,)).fetchone()[0]
    return Response(text, media_type="text/markdown; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="briefing-{opp_id}-{topic}.md"'})


@app.get("/api/legado")
def legado(gap_run_id: str | None = None, conn=Depends(get_db)):
    """Visão LEGACY: trilhas de retenção pós-Copa a partir dos dados já processados (sem IA nova)."""
    return legacy_view(conn, gap_run_id or _latest_run(conn, "gap"))


# ----------------------------------------------------------------- auditoria / exportação
@app.get("/api/audit/runs")
def audit_runs(limit: int = Query(50, ge=1, le=500), conn=Depends(get_db)):
    return [dict(r) for r in conn.execute("SELECT * FROM pipeline_runs ORDER BY started_at DESC LIMIT ?", (limit,))]


@app.get("/api/export/{gap_run_id}")
def export(gap_run_id: str, conn=Depends(get_db)):
    try:
        return bundle(conn, gap_run_id)
    except KeyError as exc:
        raise HTTPException(404, "execução do motor Gap inexistente") from exc


# ----------------------------------------------------------------- IA ao vivo (demonstração)
class AnalyzeIn(BaseModel):
    texto: str = Field(min_length=1, max_length=500)
    provider: str = Field("ollama", pattern="^(ollama|simulated)$")


@app.post("/api/radar/analisar")
def analyze_live(body: AnalyzeIn, conn=Depends(get_db)):
    """Classifica UM comentário digitado na hora, pelo mesmo caminho do pipeline:
    guard (PII + injeção + delimitadores) → IA → validação Pydantic → auditoria em ai_runs.
    O comentário NÃO entra na base da partida nem nas métricas."""
    g = sanitize(basic_normalize(body.texto))          # PII mascarada antes de normalizar
    texto_seguro = normalize(g.text)
    provider = get_provider(body.provider)
    run_id = start_run(conn, provider, "preview", 1)
    try:
        res = classify_texts(conn, provider, {"x": texto_seguro}, run_id, "preview", 1)
    except ProviderUnavailable as exc:
        raise HTTPException(503, f"IA indisponível: {exc}. Nenhum resultado simulado foi gerado.") from exc
    finish_run(conn, run_id, "ok" if res.items else "invalid")
    b = res.batches[0]
    raw = None
    if b.ai_run_id:
        raw = conn.execute("SELECT raw_output FROM ai_runs WHERE id=?", (b.ai_run_id,)).fetchone()[0]
    item = res.items.get("x")
    return {"mode": provider.mode, "provedor": provider.name, "modelo": provider.model,
            "pipeline_run_id": run_id, "ai_run_id": b.ai_run_id, "tentativas": b.attempts,
            "latencia_ms": b.latency_ms_total, "valido": item is not None, "erros_validacao": b.errors,
            "guard": {"texto_enviado_a_ia": texto_seguro, "pii_mascarada": g.pii_found,
                      "injecao_regras": g.injection_flag},
            "classificacao": json.loads(item.model_dump_json()) if item else None,
            "saida_bruta": raw}


# ----------------------------------------------------------------- dashboard
STATIC = Path(__file__).resolve().parent.parent / "static"
if STATIC.exists():
    app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/", include_in_schema=False)
def dashboard():
    return FileResponse(STATIC / "index.html")
