"""Briefing estratégico em Markdown e visão LEGACY (somente leitura, sem IA nova)."""
import pytest
from fastapi.testclient import TestClient

from app.approval import decide
from app.briefing import md
from app.gap.engine import run_gap
from app.gap.recommend import generate
from app.main import app, get_db
from tests.gap_world import MATCH, build, comment, popular_vs_emergent, rec_json
from tests.test_recommend_approval import RecProvider


@pytest.fixture
def world(conn):
    cs, catalog = popular_vs_emergent()
    # tema de legado com uma dúvida contendo marcação (texto não confiável) e outro só de opinião
    cs += [comment(f"a{i}", 60 + i, f"aa{i}", "atleta_perfil", "duvida",
                   text=f"quem é a camisa {i}? <b>**destaque**</b> | # [link](x)") for i in range(4)]
    crun = build(conn, cs, catalog)
    gap_id, res = run_gap(conn, crun, MATCH, 95)
    app.dependency_overrides[get_db] = lambda: conn
    yield TestClient(app), conn, gap_id, res
    app.dependency_overrides.clear()


def _count(conn, table):
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def test_md_escapes_untrusted_markup():
    out = md("<script>alert(1)</script> **x** [a](b) | #t `c`\nnova linha")
    for raw in ("<script>", "**x**", "[a](b)", "`c`"):
        assert raw not in out
    assert "\n" not in out and "\\<script\\>" in out


def test_briefing_pending_is_download_and_read_only(world):
    c, conn, _, res = world
    top = res["temas"]["competicoes_pos_copa"]
    before = (_count(conn, "ai_runs"), _count(conn, "decisions"))
    r = c.get(f"/api/opportunities/{top['opportunity_id']}/briefing.md")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/markdown")
    assert "attachment" in r.headers["content-disposition"] and "competicoes_pos_copa" in r.headers["content-disposition"]
    t = r.text
    assert t.startswith("# Briefing estratégico — Competições pós-Copa")
    assert "DADOS FICTÍCIOS" in t and "RASCUNHO — aguardando decisão humana" in t
    assert "## Por que este score" in t and "Ainda não há recomendação validada" in t
    assert all(f"`{e}`" in t for e in top["evidencias"])
    assert (_count(conn, "ai_runs"), _count(conn, "decisions")) == before      # nada é gerado nem decidido
    assert conn.execute("SELECT status FROM opportunities WHERE id=?", (top["opportunity_id"],)).fetchone()[0] == "pendente"


def test_briefing_includes_recommendation_decision_and_escapes_comments(world):
    c, conn, _, res = world
    top = res["temas"]["competicoes_pos_copa"]
    generate(conn, RecProvider([rec_json(ids=top["evidencias"][:3])]), top["opportunity_id"])
    decide(conn, top["opportunity_id"], "aprovada", "Editora Teste", "Pauta prioritária para o pós-Copa.")
    t = c.get(f"/api/opportunities/{top['opportunity_id']}/briefing.md").text
    assert "APROVADA para produção editorial" in t and "Editora Teste" in t
    assert "Guia explicando como acompanhar campeonatos femininos." in t
    assert "- [ ] Calendário das competições." in t and "ai\\_run #" in t
    atl = res["temas"]["atleta_perfil"]
    t2 = c.get(f"/api/opportunities/{atl['opportunity_id']}/briefing.md").text
    assert "<b>" not in t2 and "**destaque**" not in t2 and "[link](x)" not in t2


def test_briefing_404(world):
    c, *_ = world
    assert c.get("/api/opportunities/999999/briefing.md").status_code == 404


def test_legacy_view_reuses_existing_data_only(world):
    c, conn, gap_id, res = world
    before = _count(conn, "ai_runs")
    r = c.get("/api/legado").json()
    assert r["gap_run_id"] == gap_id and "DADOS FICTÍCIOS" in r["aviso"]
    temas = [t["tema"] for t in r["trilhas"]]
    assert set(temas) <= {"competicoes_pos_copa", "atleta_perfil", "historia_modalidade", "arbitragem_regras"}
    assert "lance_jogo" not in temas and temas[0] == "competicoes_pos_copa"     # ordenado por score
    for t in r["trilhas"]:
        assert all(q["intencao"] in {"duvida", "pedido_conteudo"} for q in t["perguntas_do_publico"])
        assert t["estrategia_retencao_ia"] is None                               # sem recomendação, nada é inventado
    assert r["nao_implementado"] and _count(conn, "ai_runs") == before
