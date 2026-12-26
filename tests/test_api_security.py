"""T18 (API rastreável) + T19–T21 (segurança e rotulagem de dados)."""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.db import connect
from app.gap.engine import run_gap
from app.main import app, get_db
from tests.gap_world import MATCH, build, popular_vs_emergent

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def api():
    conn = connect(":memory:")
    cs, catalog = popular_vs_emergent()
    crun = build(conn, cs, catalog)
    gap_id, res = run_gap(conn, crun, MATCH, 95)
    app.dependency_overrides[get_db] = lambda: conn
    yield TestClient(app), conn, gap_id, res
    app.dependency_overrides.clear()
    conn.close()


def test_read_routes(api):
    c, _, gap_id, _ = api
    assert c.get("/api/events").json()[0]["id"] == MATCH
    ind = c.get(f"/api/events/{MATCH}/indicators").json()["volumes"]
    assert ind["bruto"] == 18 and ind["elegiveis_para_demanda"] == 18
    tr = c.get(f"/api/events/{MATCH}/trends", params={"until_minute": 95}).json()
    assert tr["ranking"][0] == "competicoes_pos_copa" and "competicoes_pos_copa" in tr["explicacoes"]
    assert c.get(f"/api/events/{MATCH}/comments", params={"until_minute": 30}).json()["itens"]
    assert c.get("/api/catalog").json()["aviso"] == "CATÁLOGO FICTÍCIO"
    assert c.get("/api/opportunities").json()["gap_run_id"] == gap_id
    assert c.get("/api/audit/runs").status_code == 200
    assert c.get("/api/events/nao-existe/indicators").status_code == 404


def test_t18_opportunity_traceable_to_comments(api):
    c, _, gap_id, res = api
    opp_id = res["temas"]["competicoes_pos_copa"]["opportunity_id"]
    o = c.get(f"/api/opportunities/{opp_id}").json()
    assert o["status"] == "pendente" and o["fatores"]["cobertura"] == 0.0 and o["formula"].startswith("Score")
    ev = c.get(f"/api/opportunities/{opp_id}/evidence").json()["evidencias"]
    assert {e["id"] for e in ev} == set(o["evidence_comment_ids"])
    assert all(e["classificacao_ai_run_id"] and e["is_synthetic"] == 1 for e in ev)
    assert c.get("/api/opportunities/999").status_code == 404


def test_recommendation_and_decision_flow(api):
    c, conn, gap_id, res = api
    opp_id = res["temas"]["competicoes_pos_copa"]["opportunity_id"]
    body = {"decisao": "aprovada", "responsavel": "Editora", "justificativa": "Pauta pertinente ao momento."}
    assert c.post(f"/api/opportunities/{opp_id}/decision", json=body).status_code == 409   # sem recomendação
    r = c.post(f"/api/opportunities/{opp_id}/recommendation", params={"provider": "simulated"})
    assert r.status_code == 201 and r.json()["mode"] == "simulado"
    assert c.post(f"/api/opportunities/{opp_id}/recommendation", params={"provider": "gpt"}).status_code == 422
    assert c.post(f"/api/opportunities/{opp_id}/decision", json={**body, "justificativa": "curta"}).status_code == 422
    r = c.post(f"/api/opportunities/{opp_id}/decision", json={**body, "justificativa": "curta"})
    assert "justificativa obrigatória" in r.json()["detail"]                            # mensagem em PT-BR
    assert c.post(f"/api/opportunities/{opp_id}/decision", json={**body, "decisao": "publicar"}).status_code == 422
    ok = c.post(f"/api/opportunities/{opp_id}/decision", json=body)
    assert ok.status_code == 201 and ok.json()["publicacao_automatica"] is False
    again = c.post(f"/api/opportunities/{opp_id}/decision", json={**body, "decisao": "rejeitada"})
    assert again.status_code == 409
    assert c.post(f"/api/opportunities/{opp_id}/recommendation", params={"provider": "simulated"}).status_code == 409
    assert len(c.get(f"/api/opportunities/{opp_id}/decisions").json()) == 1
    exp = c.get(f"/api/export/{gap_id}").json()
    top = next(o for o in exp["oportunidades"] if o["id"] == opp_id)
    assert top["decisoes"][0]["decision"] == "aprovada" and top["evidencias"]
    assert "FICTÍCIOS" in exp["aviso"]
    assert c.get("/api/export/nao-existe").status_code == 404


def test_recommendation_model_unavailable_returns_503(api, monkeypatch):
    c, _, _, res = api
    from app.ai.base import ProviderUnavailable
    from app.ai.ollama import OllamaProvider

    def down(self, *a, **k):
        raise ProviderUnavailable("Ollama indisponível (ConnectError)")
    monkeypatch.setattr(OllamaProvider, "recommend", down)
    opp_id = res["temas"]["competicoes_pos_copa"]["opportunity_id"]
    r = c.post(f"/api/opportunities/{opp_id}/recommendation", params={"provider": "ollama"})
    assert r.status_code == 503   # sem fallback para o simulado


def test_non_local_client_is_blocked(api):
    _, conn, _, _ = api
    remote = TestClient(app, client=("203.0.113.7", 50000))
    assert remote.get("/api/events").status_code == 403


# T19 — saída da IA nunca é executada
def test_t19_no_code_execution_paths_in_app():
    pattern = re.compile(r"\b(eval|exec)\s*\(|subprocess|os\.system|os\.popen|pickle\.loads|__import__")
    offenders = [str(p.relative_to(ROOT)) for p in (ROOT / "app").rglob("*.py") if pattern.search(p.read_text("utf-8"))]
    assert offenders == []


# T20 — nenhuma credencial versionada
def test_t20_no_secrets_in_source():
    key_pattern = re.compile("sk-" + r"ant-[A-Za-z0-9_-]{10,}|" + "api" + r"_key\s*=\s*['\"][A-Za-z0-9]{16,}")
    files = [p for d in ("app", "scripts", "tests", "data") for p in (ROOT / d).rglob("*") if p.is_file()
             and p.suffix in {".py", ".json", ".csv", ".md", ".toml", ".txt"}]
    assert not [str(p) for p in files if key_pattern.search(p.read_text("utf-8", errors="ignore"))]
    assert (ROOT / ".gitignore").read_text("utf-8").count(".env") >= 1


# T21 — todo dado é marcado como sintético
def test_t21_synthetic_flags(api):
    _, conn, _, _ = api
    assert conn.execute("SELECT COUNT(*) FROM comments WHERE is_synthetic<>1").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM catalog_items WHERE is_synthetic<>1").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM matches WHERE is_synthetic<>1").fetchone()[0] == 0
