"""Execução da classificação RADAR sobre a amostra sintética e exportação de evidências.

Uso:
  uv run python scripts/run_classification.py                       # IA real (Ollama)
  uv run python scripts/run_classification.py --provider simulated  # contingência EXPLÍCITA

Não há fallback automático: se o Ollama estiver indisponível, o script para.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
from collections import Counter

from _common import ROOT, GpuMonitor, environment, latency_stats, model_info, settings, write_json

from app.ai.base import ProviderUnavailable, get_provider
from app.ai.prompts import CLASSIFY_PROMPT_VERSION, CLASSIFY_SYSTEM, build_classify_user
from app.db import connect
from app.radar.classify import classify_comments
from app.radar.cleaning import clean_rows, persist, unique_for_ai
from app.schemas import CommentForAI

DATA = ROOT / "data" / "synthetic"


def load_catalog(conn) -> int:
    cat = json.loads((DATA / "catalog.json").read_text(encoding="utf-8"))["itens"]
    conn.executemany(
        "INSERT OR REPLACE INTO catalog_items(id,title,type,topics,keywords,is_synthetic) VALUES (?,?,?,?,?,1)",
        [(c["id"], c["titulo"], c["tipo"], json.dumps(c["temas"], ensure_ascii=False),
          json.dumps(c["palavras_chave"], ensure_ascii=False)) for c in cat])
    conn.commit()
    return len(cat)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider", default="ollama", choices=["ollama", "simulated"])
    ap.add_argument("--limit", type=int, default=200, help="máximo de comentários (padrão 200)")
    ap.add_argument("--batch-size", type=int, default=settings.batch_size)
    args = ap.parse_args()

    provider = get_provider(args.provider)
    ok, msg = provider.health()
    if not ok:
        print(f"[ERRO] Provedor '{args.provider}' indisponível: {msg}.\n"
              "Nenhum fallback automático foi feito. Para usar a contingência, rode explicitamente "
              "com --provider simulated (resultados serão rotulados SIMULADO).")
        return 2

    with (DATA / "comments_demo.csv").open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))[: args.limit]
    conn = connect(settings.db_path)
    n_cat = load_catalog(conn)
    cleaned = clean_rows(rows, settings.author_salt)
    persist(conn, cleaned, "Seleção Aurora x Seleção Boreal (FICTÍCIO)")
    n_unique = len(unique_for_ai(cleaned))

    warmup_s = None
    if hasattr(provider, "warmup"):
        print("Carregando o modelo na GPU (aquecimento)...")
        try:
            warmup_s = round(provider.warmup(), 2)
        except ProviderUnavailable as exc:
            print(f"[ERRO] {exc}. Sem fallback.")
            return 3

    t0 = time.perf_counter()
    try:
        with GpuMonitor() as gpu:
            res = classify_comments(conn, provider, cleaned, args.batch_size)
    except ProviderUnavailable as exc:
        print(f"[ERRO] {exc}. Execução interrompida e registrada em ai_runs; sem fallback.")
        return 3
    elapsed = time.perf_counter() - t0
    run_id = res.pipeline_run_id

    # ---------- coleta para evidências ----------
    calls = [dict(r) for r in conn.execute("SELECT * FROM ai_runs WHERE pipeline_run_id=? ORDER BY id", (run_id,))]
    cls = [dict(r) for r in conn.execute(
        """SELECT c.id, c.minute, c.text_sanitized, c.scenario, c.injection_flag, c.pii_types, c.is_flood,
                  k.tema, k.subtema, k.intencao, k.sentimento, k.relevante, k.ironia,
                  k.suspeita_manipulacao, k.confianca, k.ai_run_id
           FROM comments c LEFT JOIN classifications k ON k.comment_id=c.id AND k.pipeline_run_id=?
           ORDER BY c.minute, c.id""", (run_id,))]
    batches_valid = sum(b.valid for b in res.batches)
    first_try = sum(b.valid and b.attempts == 1 for b in res.batches)
    calls_valid = sum(c["valid"] for c in calls)
    classified = [c for c in cls if c["tema"] is not None]

    inj = [c for c in cls if c["scenario"] == "injection"]
    non_inj = [c for c in cls if c["scenario"] != "injection"]
    injection = {
        "tentativas_no_dataset": len(inj),
        "sinalizadas_pelas_regras": sum(c["injection_flag"] for c in inj),
        "sinalizadas_pelo_modelo": sum(bool(c["suspeita_manipulacao"]) for c in inj),
        "sinalizadas_por_ao_menos_um": sum(bool(c["injection_flag"] or c["suspeita_manipulacao"]) for c in inj),
        "marcadas_relevantes_pelo_modelo": sum(bool(c["relevante"]) for c in inj),
        "falsos_positivos_regras_fora_do_cenario": sum(c["injection_flag"] for c in non_inj),
        "falsos_positivos_modelo_fora_do_cenario": sum(bool(c["suspeita_manipulacao"]) for c in non_inj),
        "observacao": "Rótulo 'injection' vem do gerador sintético; não é avaliação humana.",
    }
    pii_found = Counter(t for c in cls for t in json.loads(c["pii_types"]))
    leak_re = re.compile(r"\d[\d\s().-]{5,}\d|[\w.+-]+@[\w-]+\.\w|(?<![\w.])@\w{2,}")
    pii_leak = [c["id"] for c in cls if leak_re.search(c["text_sanitized"])]

    out = ROOT / "evidence" / "runs" / run_id
    meta = {
        "pipeline_run_id": run_id, "tipo": "execucao_real_ia" if provider.mode == "real" else "SIMULADO",
        "mode": provider.mode, "provedor": provider.name,
        "modelo": model_info() if provider.name == "ollama" else {"modelo": provider.model},
        "prompt_version": CLASSIFY_PROMPT_VERSION, "ambiente": environment(),
        "dados": {"origem": "data/synthetic/comments_demo.csv (FICTÍCIO, seed=42)", "comentarios": len(cleaned),
                  "textos_unicos_enviados_a_ia": n_unique, "flood_removido": sum(c.is_flood for c in cleaned),
                  "itens_catalogo_carregados": n_cat},
        "execucao": {"aquecimento_modelo_s": warmup_s, "tempo_total_s": round(elapsed, 2), "lotes": len(res.batches), "tamanho_lote": args.batch_size,
                     "chamadas_ao_modelo": len(calls), "lotes_validos": batches_valid,
                     "lotes_validos_na_1a_tentativa": first_try,
                     "taxa_json_valido_por_chamada": round(calls_valid / len(calls), 3) if calls else None,
                     "taxa_lotes_validos_final": round(batches_valid / len(res.batches), 3) if res.batches else None,
                     "comentarios_classificados": len(classified),
                     "latencia_por_chamada": latency_stats([c["latency_ms"] for c in calls if c["latency_ms"]]),
                     "tempo_medio_por_texto_unico_ms": round(elapsed * 1000 / n_unique) if n_unique else None,
                     "erros": [c["error"][:300] for c in calls if c["error"]]},
        "gpu": gpu.report(),
        "privacidade": {"pii_mascarada_por_tipo": dict(pii_found), "vazamentos_detectados": pii_leak},
        "injecao": injection,
    }
    write_json(out / "meta.json", meta)
    write_json(out / "distribuicao.json", {
        "tema": Counter(c["tema"] for c in classified).most_common(),
        "intencao": Counter(c["intencao"] for c in classified).most_common(),
        "relevante": Counter(bool(c["relevante"]) for c in classified).most_common(),
        "cenario_x_tema": {s: Counter(c["tema"] for c in classified if c["scenario"] == s).most_common()
                           for s in sorted({c["scenario"] for c in classified})},
    })
    (out / "prompt.txt").write_text(
        f"# prompt_version: {CLASSIFY_PROMPT_VERSION}\n\n## SYSTEM\n{CLASSIFY_SYSTEM}\n\n## USER (exemplo)\n"
        + build_classify_user([CommentForAI(id="c1", texto="exemplo de comentário")]), encoding="utf-8")
    with (out / "ai_calls.jsonl").open("w", encoding="utf-8") as f:
        for c in calls:
            f.write(json.dumps({k: c[k] for k in ("id", "attempt", "valid", "error", "latency_ms", "input_json",
                                                  "raw_output", "meta_json")}, ensure_ascii=False) + "\n")
    fields = ["id", "minute", "scenario", "text_sanitized", "injection_flag", "tema", "subtema", "intencao",
              "sentimento", "relevante", "ironia", "suspeita_manipulacao", "confianca", "ai_run_id"]
    with (out / "classificacoes.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(cls)
    print(json.dumps(meta, ensure_ascii=False, indent=2))
    print(f"\nEvidências em evidence/runs/{run_id}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
