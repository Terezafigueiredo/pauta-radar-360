"""Execução REAL completa do pipeline e exportação de evidências.

comentários sintéticos → limpeza → classificação (Qwen3:8B) → agregação → tendências →
cobertura → Opportunity Gap Score (minutos fixos) → recomendações (Qwen3:8B) → PENDENTE.

A decisão humana NÃO é simulada: é registrada depois pela responsável com
scripts/decide.py, que atualiza as evidências desta execução.

Uso: uv run python scripts/run_pipeline.py
"""
from __future__ import annotations

import csv
import json
import shutil
import sys
import time
from pathlib import Path

from _common import ROOT, GpuMonitor, environment, latency_stats, model_info, settings, write_json

from app.ai.base import ProviderUnavailable, get_provider
from app.ai.prompts import (CLASSIFY_PROMPT_VERSION, CLASSIFY_SYSTEM, RECOMMEND_PROMPT_VERSION,
                            RECOMMEND_SYSTEM)
from app.db import connect
from app.export import bundle
from app.gap import aggregate as agg
from app.gap.coverage import SATURATION, catalog_from_db, load_catalog_file, persist_catalog
from app.gap.engine import GAP_VERSION, explain, run_gap
from app.gap.recommend import RecommendationError, generate
from app.gap.scoring import DEFAULT_WEIGHTS, FORMULA, MIN_AUTHORS, MIN_EVIDENCES, sensitivity
from app.radar.classify import classify_comments
from app.radar.cleaning import clean_rows, persist

DATA = ROOT / "data" / "synthetic"
MATCH_ID = "partida-demo-01"
CHECKPOINTS = [15, 30, 45, 60, 75, 90, 95]     # grade fixa, definida antes de ver os resultados
EMERGENT = "competicoes_pos_copa"


def pick_popular(final: dict) -> str:
    """Tema popular de referência: elegível, cobertura >= 80 e maior número de autores (critério objetivo)."""
    cands = [(d["brutos"]["autores"], t) for t, d in final["temas"].items()
             if d["elegivel"] and d["fatores"]["cobertura"] >= 80 and t != EMERGENT]
    return max(cands)[1]


def theme_row(t: str, d: dict) -> dict:
    g = d["brutos"]["crescimento"]
    return {"tema": t, "posicao": d.get("rank"), "elegivel": d["elegivel"], "score": d["score"],
            "fatores": d["fatores"], "contribuicoes": d["contribuicoes"], "autores": d["brutos"]["autores"],
            "mencoes": d["brutos"]["mencoes"], "acionaveis": d["brutos"]["mencoes_acionaveis"],
            "crescimento": {k: g[k] for k in ("recente", "anterior", "absoluto", "relativo", "status")},
            "itens_catalogo": len(d["cobertura"]["itens"]), "motivos_inelegibilidade": d["motivos_inelegibilidade"],
            "explicacao": explain(t, d)}


def main() -> int:
    provider = get_provider("ollama")
    ok, msg = provider.health()
    if not ok:
        print(f"[ERRO] Ollama indisponível: {msg}. Pipeline real interrompido; sem fallback.")
        return 2

    # Banco novo; o anterior é preservado uma vez como cópia local (fora do Git).
    db = settings.db_path
    if db.exists():
        backup = db.with_name("radar_anterior.db")
        if not backup.exists():
            shutil.copy2(db, backup)
        db.unlink()
    conn = connect(db)
    timings: dict[str, float] = {}

    t = time.perf_counter()
    rows = list(csv.DictReader((DATA / "comments_demo.csv").open(encoding="utf-8")))
    cleaned = clean_rows(rows, settings.author_salt)
    persist(conn, cleaned, "Seleção Aurora x Seleção Boreal (FICTÍCIO)")
    n_cat = persist_catalog(conn, load_catalog_file(DATA / "catalog.json"))
    timings["limpeza_e_carga_s"] = round(time.perf_counter() - t, 3)

    timings["aquecimento_modelo_s"] = round(provider.warmup(), 2)
    with GpuMonitor() as gpu:
        t = time.perf_counter()
        try:
            cres = classify_comments(conn, provider, cleaned, settings.batch_size)
        except ProviderUnavailable as exc:
            print(f"[ERRO] {exc}. Sem fallback.")
            return 3
        timings["classificacao_ia_s"] = round(time.perf_counter() - t, 2)
        classify_run = cres.pipeline_run_id

        t = time.perf_counter()
        gaps: dict[int, tuple[str, dict]] = {m: run_gap(conn, classify_run, MATCH_ID, m) for m in CHECKPOINTS}
        timings["motor_gap_todos_minutos_s"] = round(time.perf_counter() - t, 3)
        final_id, final = gaps[95]

        t = time.perf_counter()
        sens = {m: sensitivity({th: d["fatores"] for th, d in gaps[m][1]["temas"].items() if d["elegivel"]})
                for m in (60, 75, 95)}
        timings["sensibilidade_s"] = round(time.perf_counter() - t, 3)

        rec_results = []
        t = time.perf_counter()
        for th in final["ranking"]:
            oid = final["temas"][th]["opportunity_id"]
            try:
                out = generate(conn, provider, oid)
                rec_results.append({"tema": th, "opportunity_id": oid, "valida": True, "tentativas": out.attempts,
                                    "erros_de_validacao": out.errors, "latencia_ms": out.latency_ms_total,
                                    "ai_run_ids": out.ai_run_ids})
            except RecommendationError as exc:
                rec_results.append({"tema": th, "opportunity_id": oid, "valida": False, "codigo": exc.code,
                                    "erro": str(exc)[:600]})
                if exc.code == 503:
                    break
        timings["recomendacoes_ia_s"] = round(time.perf_counter() - t, 2)

    # ------------------------------------------------------------------ evidências
    out_dir = ROOT / "evidence" / "pipeline" / final_id
    popular = pick_popular(final)
    comparison = []
    for m in CHECKPOINTS:
        res = gaps[m][1]
        comparison.append({"minuto": m, **{label: (theme_row(th, res["temas"][th]) if th in res["temas"] else None)
                                           for label, th in (("popular", popular), ("emergente", EMERGENT))}})
    write_json(out_dir / "meta.json", {
        "tipo": "execucao_real_completa", "mode": "real", "gap_run_final": final_id,
        "gap_runs_por_minuto": {m: gaps[m][0] for m in CHECKPOINTS}, "classify_run": classify_run,
        "modelo": model_info(), "ambiente": environment(),
        "versoes": {"prompt_classificacao": CLASSIFY_PROMPT_VERSION,
                    "prompt_recomendacao": RECOMMEND_PROMPT_VERSION, "motor_gap": GAP_VERSION},
        "dados": {"origem": "data/synthetic/comments_demo.csv (FICTÍCIO, seed=42)", "itens_catalogo": n_cat},
        "tempos": timings, "gpu": gpu.report(),
        "classificacao": {"lotes": len(cres.batches), "lotes_validos": sum(b.valid for b in cres.batches),
                          "lotes_validos_1a_tentativa": sum(b.valid and b.attempts == 1 for b in cres.batches)},
        "recomendacoes": rec_results,
    })
    write_json(out_dir / "volumes_por_minuto.json", {m: gaps[m][1]["volumes"] for m in CHECKPOINTS})
    write_json(out_dir / "tendencias_final.json", final["series"])
    write_json(out_dir / "ranking_por_minuto.json",
               {m: {"gap_run_id": gaps[m][0], "ranking_elegiveis": gaps[m][1]["ranking"],
                    "temas": [theme_row(th, d) for th, d in
                              sorted(gaps[m][1]["temas"].items(), key=lambda x: -x[1]["score"])]}
                for m in CHECKPOINTS})
    write_json(out_dir / "cobertura.json", {th: d["cobertura"] for th, d in final["temas"].items()})
    write_json(out_dir / "comparacao_popular_x_emergente.json",
               {"popular_criterio": "elegível, cobertura >= 80 e mais autores no minuto 95",
                "tema_popular": popular, "tema_emergente": EMERGENT, "por_minuto": comparison})
    write_json(out_dir / "sensibilidade.json", sens)
    (out_dir / "formulas.md").write_text(f"""# Fórmulas do motor Opportunity Gap ({GAP_VERSION})

{FORMULA}  (pesos-hipótese: {DEFAULT_WEIGHTS})

| Fator | Cálculo (0–100) |
|---|---|
| Demanda | 100 × autores distintos do tema / maior nº de autores entre os temas analisados |
| Crescimento | janela recente ({agg.TREND_WINDOW} min) × anterior; suavizado = (recente − anterior) / (anterior + {agg.SMOOTHING}); fator = 100 × clip(suavizado / {agg.GROWTH_CAP}, 0, 1). Sem histórico (minuto < {2 * agg.TREND_WINDOW}) ou recente < {agg.MIN_RECENT} → 0 |
| Intenção | 100 × menções acionáveis (dúvida, pedido de conteúdo, interesse comercial) / menções do tema |
| Cobertura | 100 × min(1, Σ pesos / {SATURATION:g}); item com o tema principal = 1,0; secundário = 0,5 |

Menção elegível: não flood, sem sinal de injeção (regras ou modelo), intenção ≠ spam, relevante, tema ≠ outro.
Elegibilidade da oportunidade: ≥ {MIN_EVIDENCES} evidências distintas (texto e autor) e ≥ {MIN_AUTHORS} autores distintos.
Cobertura medida apenas no catálogo FICTÍCIO: ausência aqui não prova ausência de conteúdo em um acervo real.
""", encoding="utf-8")
    prompts = out_dir / "prompts"
    prompts.mkdir(parents=True, exist_ok=True)
    (prompts / f"{CLASSIFY_PROMPT_VERSION}.txt").write_text(CLASSIFY_SYSTEM, encoding="utf-8")
    (prompts / f"{RECOMMEND_PROMPT_VERSION}.txt").write_text(RECOMMEND_SYSTEM, encoding="utf-8")
    for kind, fname in (("classify", "ai_calls_classificacao.jsonl"), ("recommend", "ai_calls_recomendacao.jsonl")):
        with (out_dir / fname).open("w", encoding="utf-8") as f:
            for r in conn.execute("SELECT id, pipeline_run_id, attempt, valid, error, latency_ms, input_json, "
                                  "raw_output, meta_json FROM ai_runs WHERE kind=? ORDER BY id", (kind,)):
                f.write(json.dumps(dict(r), ensure_ascii=False) + "\n")
    calls = [dict(r) for r in conn.execute("SELECT kind, valid, latency_ms FROM ai_runs")]
    write_json(out_dir / "latencias.json", {k: latency_stats([c["latency_ms"] for c in calls
                                                              if c["kind"] == k and c["latency_ms"]])
                                            for k in ("classify", "recommend")})
    write_json(out_dir / "pacote_final.json", bundle(conn, final_id))
    write_json(out_dir / "decisoes.json", {"status": "aguardando decisão humana", "decisoes": []})

    print(json.dumps({"gap_run_final": final_id, "tempos": timings, "gpu": gpu.report(),
                      "ranking_final": final["ranking"], "popular": popular,
                      "recomendacoes": [{k: r[k] for k in ("tema", "valida", "opportunity_id")} for r in rec_results]},
                     ensure_ascii=False, indent=2))
    print(f"\nEvidências em evidence/pipeline/{final_id}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
