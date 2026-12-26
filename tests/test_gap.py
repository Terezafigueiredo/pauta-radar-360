"""T11–T15 + cenários do motor Opportunity Gap."""
import json

import pytest

from app.gap import aggregate as agg
from app.gap.coverage import coverage
from app.gap.engine import analyze, explain, run_gap
from app.gap.scoring import (DEFAULT_WEIGHTS, kendall_tau, perturb, rank, score, sensitivity)
from tests.gap_world import MATCH, build, cat_item, comment, popular_vs_emergent


def _m(minute, author, tema="t"):
    return agg.Mention(f"x{minute}{author}", minute, author, f"k{minute}{author}", "txt", tema, "", "duvida", 0.9)


# T11 — crescimento, divisão por zero e histórico insuficiente
def test_t11_growth_known_values():
    ms = [_m(m, f"a{m}") for m in (45, 50)] + [_m(m, f"b{m}") for m in (80, 85, 90, 92)]
    g = agg.growth(ms, 95)      # recente (75,95] = 4 ; anterior (55,75] = 0... 45/50 ficam fora
    assert (g["recente"], g["anterior"]) == (4, 0)
    assert g["relativo"] is None and g["status"] == "novo_interesse"     # divisão por zero evitada
    assert g["fator"] == 100.0                                           # 4/(0+2)=2 → saturado
    ms2 = [_m(m, f"c{m}") for m in (60, 65, 70)] + [_m(m, f"d{m}") for m in (80, 90, 91)]
    g2 = agg.growth(ms2, 95)
    assert (g2["recente"], g2["anterior"], g2["relativo"], g2["fator"]) == (3, 3, 0.0, 0.0)


def test_t11_growth_without_history():
    g = agg.growth([_m(10, "a"), _m(20, "b"), _m(30, "c")], 35)
    assert g["status"] == "historico_insuficiente" and g["fator"] == 0.0


def test_t11_growth_low_volume_and_decline():
    assert agg.growth([_m(90, "a")], 95)["status"] == "volume_insuficiente"
    ms = [_m(m, f"a{m}") for m in (60, 62, 64, 66, 68)] + [_m(90, "z"), _m(91, "y")]
    assert agg.growth(ms, 95)["fator"] == 0.0     # queda → 0, nunca negativo


def test_series_windows():
    s = agg.series([_m(1, "a", "x"), _m(14, "b", "x"), _m(16, "a", "x")], 29, window=15)
    assert [p["autores"] for p in s["x"]] == [2, 1]


# T12 — cobertura
def test_t12_coverage_levels_and_empty_catalog():
    cat = [cat_item(f"c{i}", ["lance_jogo"]) for i in range(6)] + [cat_item("s", ["tatica_escalacao", "atleta_perfil"])]
    assert coverage("lance_jogo", cat)["cobertura"] == 100.0
    assert coverage("atleta_perfil", cat)["cobertura"] == 10.0          # 1 item secundário = 0,5/5
    assert coverage("competicoes_pos_copa", cat)["cobertura"] == 0.0
    assert coverage("lance_jogo", [])["cobertura"] == 0.0
    assert "não prova" in coverage("x", [])["aviso"]


# T13 — score: fórmula exata e limites
def test_t13_score_formula_and_bounds():
    f = {"demanda": 40, "crescimento": 80, "intencao": 50, "cobertura": 20}
    assert score(f) == round(0.25 * 40 + 0.25 * 80 + 0.20 * 50 + 0.30 * 80, 1) == 64.0
    assert score({"demanda": 100, "crescimento": 100, "intencao": 100, "cobertura": 0}) == 100.0
    assert score({"demanda": 0, "crescimento": 0, "intencao": 0, "cobertura": 100}) == 0.0
    assert score({"demanda": 250, "crescimento": -50, "intencao": 100, "cobertura": -10}) == 75.0  # clip 0–100
    assert abs(sum(DEFAULT_WEIGHTS.values()) - 1.0) < 1e-9


# T14 — spam, flood, injeção e duplicados não distorcem
def test_t14_spam_flood_injection_duplicates(conn):
    cs = [comment(f"f{i}", 80 + i, "mesmo_autor", "produtos_patrocinio", flood=i > 0) for i in range(10)]
    cs += [comment("s1", 82, "x1", "produtos_patrocinio", "spam"),
           comment("i1", 83, "x2", "produtos_patrocinio", injection=True),
           comment("i2", 84, "x3", "produtos_patrocinio", suspeita=True),
           comment("r1", 85, "x4", "produtos_patrocinio", relevante=False)]
    cs += [comment(f"d{i}", 86 + i, f"dup{i}", "produtos_patrocinio", text="mesmo texto") for i in range(3)]
    run = build(conn, cs)
    rows = agg.load_rows(conn, run, MATCH, 95)
    v = agg.volumes(rows)
    assert v["bruto"] == 17 and v["flood_removido"] == 9 and v["apos_limpeza"] == 8
    assert v["elegiveis_para_demanda"] == 4         # 1 do autor do flood + 3 duplicados de autores distintos
    res = analyze(rows, [], 95)
    t = res["temas"]["produtos_patrocinio"]
    assert t["brutos"]["autores"] == 4
    assert len(t["evidencias"]) == 2               # "mesmo texto" conta uma vez como evidência
    assert not t["elegivel"] and "evidências distintas insuficientes" in t["motivos_inelegibilidade"][0]


def test_insufficient_evidence_is_not_ranked(conn):
    cs = [comment("a", 90, "u1", "historia_modalidade"), comment("b", 91, "u2", "historia_modalidade")]
    cs += [comment(f"l{i}", 10 + i, f"v{i}", "lance_jogo", "opiniao") for i in range(4)]
    res = analyze(agg.load_rows(conn, build(conn, cs), MATCH, 95), [], 95)
    assert res["ranking"] == ["lance_jogo"]
    assert "rank" not in res["temas"]["historia_modalidade"]
    assert "fora do ranking" in explain("historia_modalidade", res["temas"]["historia_modalidade"])


# Cenário central: popular coberto × emergente sem cobertura
def test_emergent_uncovered_beats_popular_covered(conn):
    cs, catalog = popular_vs_emergent()
    res = analyze(agg.load_rows(conn, build(conn, cs, catalog), MATCH, 95), catalog, 95)
    pop, eme = res["temas"]["lance_jogo"], res["temas"]["competicoes_pos_copa"]
    assert pop["brutos"]["autores"] > eme["brutos"]["autores"]          # popular tem mais volume
    assert pop["fatores"]["cobertura"] == 100.0 and eme["fatores"]["cobertura"] == 0.0
    assert res["ranking"][0] == "competicoes_pos_copa"                 # mas o emergente é a oportunidade
    assert eme["score"] > pop["score"]


def test_ranking_flips_under_popularity_only_weights(conn):
    cs, catalog = popular_vs_emergent()
    res = analyze(agg.load_rows(conn, build(conn, cs, catalog), MATCH, 95), catalog, 95)
    themes = {t: d["fatores"] for t, d in res["temas"].items() if d["elegivel"]}
    pop_only = {"demanda": 1.0, "crescimento": 0.0, "intencao": 0.0, "lacuna": 0.0}
    assert rank(themes, pop_only)[0] == "lance_jogo"


# Estabilidade do ranking / sensibilidade
def test_sensitivity_and_perturbation():
    w = perturb(DEFAULT_WEIGHTS, "lacuna", 0.10)
    assert abs(sum(w.values()) - 1.0) < 1e-9 and abs(w["lacuna"] - 0.40) < 1e-9
    assert perturb(DEFAULT_WEIGHTS, "intencao", -0.5) is None
    themes = {"a": {"demanda": 100, "crescimento": 90, "intencao": 90, "cobertura": 0},
              "b": {"demanda": 50, "crescimento": 20, "intencao": 40, "cobertura": 60},
              "c": {"demanda": 10, "crescimento": 0, "intencao": 10, "cobertura": 100}}
    s = sensitivity(themes)
    assert s["ranking_base"] == ["a", "b", "c"]
    assert s["resumo"]["top1_estavel_pct"] == 100.0 and s["resumo"]["kendall_tau_min"] == 1.0
    assert s["alternativas"]["somente_popularidade"]["ranking"][0] == "a"


def test_kendall_tau():
    assert kendall_tau(["a", "b", "c"], ["a", "b", "c"]) == 1.0
    assert kendall_tau(["a", "b", "c"], ["c", "b", "a"]) == -1.0


# T15 — oportunidade persistida: pendente, rastreável
def test_t15_opportunities_persisted_pending(conn):
    cs, catalog = popular_vs_emergent()
    crun = build(conn, cs, catalog)
    gap_id, res = run_gap(conn, crun, MATCH, 95)
    rows = [dict(r) for r in conn.execute("SELECT * FROM opportunities WHERE pipeline_run_id=?", (gap_id,))]
    assert {r["status"] for r in rows} == {"pendente"}
    assert {r["mode"] for r in rows} == {"real"}
    top = next(r for r in rows if r["rank"] == 1)
    assert top["topic"] == "competicoes_pos_copa" and len(json.loads(top["evidence_comment_ids"])) >= 3
    f = json.loads(top["factors_json"])
    assert f["formula"].startswith("Score") and f["pesos"] == DEFAULT_WEIGHTS


def test_gap_mode_follows_classification_mode(conn):
    cs, catalog = popular_vs_emergent()
    gap_id, _ = run_gap(conn, build(conn, cs, catalog, mode="simulado"), MATCH, 95)
    assert {r[0] for r in conn.execute("SELECT mode FROM opportunities WHERE pipeline_run_id=?", (gap_id,))} == {"simulado"}


def test_gap_unknown_classify_run(conn):
    with pytest.raises(ValueError):
        run_gap(conn, "nao-existe", MATCH, 95)
