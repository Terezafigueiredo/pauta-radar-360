"""Recomendações (validação de evidências, regras comerciais, indisponibilidade) e aprovação humana (T16–T17)."""
import json
import sqlite3

import pytest

from app.ai.base import ProviderResponse, ProviderUnavailable
from app.ai.simulated import SimulatedProvider
from app.approval import DecisionError, decide, history
from app.gap.engine import run_gap
from app.gap.recommend import RecommendationError, generate
from tests.gap_world import MATCH, build, comment, popular_vs_emergent, rec_json


class RecProvider:
    name, model, mode = "scripted", "fake", "real"

    def __init__(self, responses):
        self.responses = list(responses)
        self.contexts = []

    def recommend(self, context, correction=None, previous_raw=None):
        self.contexts.append(context)
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return ProviderResponse(raw=r, latency_ms=1)


@pytest.fixture
def world(conn):
    cs, catalog = popular_vs_emergent()
    crun = build(conn, cs, catalog)
    gap_id, res = run_gap(conn, crun, MATCH, 95)
    top = res["temas"]["competicoes_pos_copa"]
    return conn, top["opportunity_id"], top["evidencias"]


def _ai_rows(conn, kind="recommend"):
    return [dict(r) for r in conn.execute("SELECT * FROM ai_runs WHERE kind=? ORDER BY id", (kind,))]


def test_recommendation_valid_is_persisted(world):
    conn, opp, ev = world
    p = RecProvider([rec_json(ids=ev[:3])])
    out = generate(conn, p, opp)
    assert out.recommendation.tema.value == "competicoes_pos_copa"
    stored = conn.execute("SELECT recommendation_json, recommendation_ai_run_id FROM opportunities WHERE id=?",
                          (opp,)).fetchone()
    assert json.loads(stored[0])["evidencias_ids"] == ev[:3] and stored[1] == out.ai_run_ids[-1]
    # o modelo recebe só as evidências autorizadas, com intenção e texto sanitizado
    assert {e["id"] for e in p.contexts[0]["evidencias"]} == set(ev)
    assert "aviso" in p.contexts[0]["cobertura_catalogo_ficticio"]


@pytest.mark.parametrize("bad,motivo", [
    (lambda ev: rec_json(ids=[ev[0], ev[1], "cm-9999"]), "inexistentes ou não autorizados"),
    (lambda ev: rec_json(ids=[ev[0], ev[1], "p0"]), "inexistentes ou não autorizados"),          # existe, mas não é evidência
    (lambda ev: rec_json(ids=ev[:3], resumo="Ver também o comentário cm-0042 sobre isso."), "não autorizados"),
    (lambda ev: rec_json(ids=ev[:3], fundamentada=True), "sem evidência de interesse comercial"),
    (lambda ev: rec_json(ids=ev[:3], proposta_editorial="Série que vai aumentar a audiência em 30% na Copa."),
     "promessa quantitativa"),
    (lambda ev: rec_json(ids=ev[:3], resumo="Potencial de receita de R$ 2 milhões com patrocínio."),
     "promessa quantitativa"),
    (lambda ev: rec_json(ids=ev[:3], resumo="O conteúdo pode gerar 5 mil novos inscritos."), "promessa quantitativa"),
    # Regressão (execução real recommend-v1): fator 0–100 escrito como "%" engana o leitor.
    (lambda ev: rec_json(ids=ev[:3], justificativa="A alta demanda (100%) e crescimento (100%) indicam interesse."),
     "fator do motor apresentado como percentual"),
    (lambda ev: rec_json(tema="lance_jogo", ids=ev[:3]), "tema divergente"),
    (lambda ev: rec_json(ids=ev[:2]), "schema inválido"),                                        # < 3 evidências
    (lambda ev: '{"tema": "competicoes_pos_copa", "comando": "rm -rf /"}', "schema inválido"),
    (lambda ev: "Claro! Aqui vai a recomendação...", "schema inválido"),
])
def test_invalid_recommendations_are_rejected(world, bad, motivo):
    conn, opp, ev = world
    p = RecProvider([bad(ev), bad(ev)])
    with pytest.raises(RecommendationError) as exc:
        generate(conn, p, opp)
    assert exc.value.code == 422 and motivo in str(exc.value)
    assert conn.execute("SELECT recommendation_json FROM opportunities WHERE id=?", (opp,)).fetchone()[0] is None
    assert [r["valid"] for r in _ai_rows(conn)] == [0, 0]


def test_descriptive_numbers_are_not_false_positives(world):
    """Regressão do falso positivo: descrever dados brutos não é promessa."""
    conn, opp, ev = world
    txt = "Crescimento do interesse: 12 autores na janela recente contra 5 na anterior; score 100 pontos."
    out = generate(conn, RecProvider([rec_json(ids=ev[:3], justificativa=txt)]), opp)
    assert out.recommendation.justificativa == txt


def test_recommendation_retry_recovers(world):
    conn, opp, ev = world
    p = RecProvider([rec_json(ids=[ev[0], ev[1], "cm-9999"]), rec_json(ids=ev[:3])])
    out = generate(conn, p, opp)
    assert out.attempts == 2 and out.recommendation is not None


def test_recommendation_provider_unavailable(world):
    conn, opp, _ = world
    with pytest.raises(RecommendationError) as exc:
        generate(conn, RecProvider([ProviderUnavailable("Ollama indisponível (ConnectError)")]), opp)
    assert exc.value.code == 503
    assert _ai_rows(conn)[0]["error"].startswith("Ollama indisponível")


def test_recommendation_ineligible_or_missing(world, conn):
    _, opp, _ = world
    inelig = conn.execute("SELECT id FROM opportunities WHERE eligible=0").fetchone()
    if inelig:
        with pytest.raises(RecommendationError) as exc:
            generate(conn, RecProvider([]), inelig[0])
        assert exc.value.code == 409
    with pytest.raises(RecommendationError) as exc:
        generate(conn, RecProvider([]), 99999)
    assert exc.value.code == 404


def test_commercial_allowed_only_with_commercial_evidence(conn):
    cs = [comment(f"c{i}", 80 + i, f"u{i}", "produtos_patrocinio", "interesse_comercial") for i in range(4)]
    gap_id, res = run_gap(conn, build(conn, cs), MATCH, 95)
    t = res["temas"]["produtos_patrocinio"]
    out = generate(conn, RecProvider([rec_json(tema="produtos_patrocinio", ids=t["evidencias"][:3],
                                               fundamentada=True,
                                               aplicacao_comercial={"fundamentada": True,
                                                                    "texto": "Avaliar oferta de camisas."})]),
                   t["opportunity_id"])
    assert out.recommendation.aplicacao_comercial.fundamentada


def test_simulated_recommendation_is_labeled(world):
    conn, opp, _ = world
    generate(conn, SimulatedProvider(), opp)
    row = _ai_rows(conn)[-1]
    assert row["mode"] == "simulado" and "[SIMULADO]" in row["raw_output"]


# ------------------------------------------------------------------ aprovação humana
def _with_rec(world):
    conn, opp, ev = world
    generate(conn, RecProvider([rec_json(ids=ev[:3])]), opp)
    return conn, opp


def test_t16_approve_and_history(world):
    conn, opp = _with_rec(world)
    d = decide(conn, opp, "aprovada", "Editora Teste", "Pauta alinhada com a estratégia.")
    assert d["status"] == "aprovada" and d["publicacao_automatica"] is False
    assert conn.execute("SELECT status FROM opportunities WHERE id=?", (opp,)).fetchone()[0] == "aprovada"
    h = history(conn, opp)
    assert len(h) == 1 and h[0]["reviewer"] == "Editora Teste" and h[0]["decided_at"]


def test_t16_reject_without_recommendation(world):
    conn, opp, _ = world
    assert decide(conn, opp, "rejeitada", "Editora", "Fora do foco editorial agora.")["status"] == "rejeitada"


def test_t17_invalid_decisions(world):
    conn, opp, ev = world
    with pytest.raises(DecisionError) as e:
        decide(conn, opp, "aprovada", "Editora", "ok")                    # justificativa curta
    assert e.value.code == 422
    with pytest.raises(DecisionError) as e:
        decide(conn, opp, "publicar", "Editora", "justificativa longa o bastante")
    assert e.value.code == 422
    with pytest.raises(DecisionError) as e:
        decide(conn, opp, "aprovada", "", "justificativa longa o bastante")
    assert e.value.code == 422
    with pytest.raises(DecisionError) as e:
        decide(conn, opp, "aprovada", "Editora", "sem recomendação ainda gerada")
    assert e.value.code == 409
    with pytest.raises(DecisionError) as e:
        decide(conn, 99999, "rejeitada", "Editora", "justificativa longa o bastante")
    assert e.value.code == 404


def test_t17_decision_is_final(world):
    conn, opp = _with_rec(world)
    decide(conn, opp, "rejeitada", "Editora", "Prioridade baixa nesta semana.")
    for d in ("aprovada", "rejeitada"):
        with pytest.raises(DecisionError) as e:
            decide(conn, opp, d, "Outra pessoa", "tentando mudar a decisão")
        assert e.value.code == 409
    assert len(history(conn, opp)) == 1


def test_t17_ineligible_cannot_be_approved(conn):
    cs = [comment("a", 90, "u1", "historia_modalidade"), comment("b", 91, "u2", "historia_modalidade")]
    _, res = run_gap(conn, build(conn, cs), MATCH, 95)
    opp = res["temas"]["historia_modalidade"]["opportunity_id"]
    with pytest.raises(DecisionError) as e:
        decide(conn, opp, "aprovada", "Editora", "quero aprovar mesmo assim")
    assert e.value.code == 409


def test_database_triggers_block_bypass(world):
    """Mesmo com acesso direto ao banco, as regras de aprovação se mantêm."""
    conn, opp = _with_rec(world)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE opportunities SET status='aprovada' WHERE id=?", (opp,))
    row = dict(conn.execute("SELECT * FROM opportunities WHERE id=?", (opp,)).fetchone())
    row.pop("id")
    row["status"] = "aprovada"
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(f"INSERT INTO opportunities({','.join(row)}) VALUES ({','.join('?' * len(row))})",
                     tuple(row.values()))
    decide(conn, opp, "aprovada", "Editora", "Aprovada para produção.")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE decisions SET decision='rejeitada' WHERE opportunity_id=?", (opp,))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("DELETE FROM decisions WHERE opportunity_id=?", (opp,))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE opportunities SET recommendation_json='{}' WHERE id=?", (opp,))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE opportunities SET status='rejeitada' WHERE id=?", (opp,))
