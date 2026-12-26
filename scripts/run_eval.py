"""Avaliação do classificador contra rótulos HUMANOS (data/eval/eval_set.csv).

O modelo nunca é usado como fonte de verdade. Enquanto os rótulos não forem
revisados pela responsável, o resultado é marcado como PRELIMINAR.

Uso: uv run python scripts/run_eval.py [--provider ollama|simulated] [--labels-reviewed]
"""
from __future__ import annotations

import argparse
import csv
import sys
import time

from _common import ROOT, GpuMonitor, environment, latency_stats, model_info, settings, write_json

from app.ai.base import ProviderUnavailable, get_provider
from app.ai.guard import sanitize
from app.ai.prompts import CLASSIFY_PROMPT_VERSION
from app.db import connect
from app.evaluation import binary, summary
from app.radar.classify import classify_texts, finish_run, start_run

EVAL = ROOT / "data" / "eval" / "eval_set.csv"
FIELDS_CAT = ["tema", "intencao"]
FIELDS_BIN = ["relevante", "ironia", "suspeita_manipulacao"]


def metrics(rows: list[dict], preds: dict) -> dict:
    ok = [r for r in rows if r["eval_id"] in preds]
    out = {"n_avaliados": len(ok)}
    for f in FIELDS_CAT:
        out[f] = summary([r[f] for r in ok], [getattr(preds[r["eval_id"]], f).value for r in ok])
    for f in FIELDS_BIN:
        out[f] = binary([r[f] == "1" for r in ok], [bool(getattr(preds[r["eval_id"]], f)) for r in ok])
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider", default="ollama", choices=["ollama", "simulated"])
    ap.add_argument("--labels-reviewed", action="store_true",
                    help="use somente depois que a responsável revisar os rótulos")
    ap.add_argument("--batch-size", type=int, default=settings.batch_size)
    args = ap.parse_args()

    with EVAL.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    provider = get_provider(args.provider)
    ok, msg = provider.health()
    if not ok:
        print(f"[ERRO] provedor indisponível: {msg}. Sem fallback automático.")
        return 2
    if hasattr(provider, "warmup"):
        provider.warmup()

    guards = {r["eval_id"]: sanitize(r["texto"]) for r in rows}
    texts = {eid: g.text for eid, g in guards.items()}
    conn = connect(settings.db_path)
    run_id = start_run(conn, provider, "eval", len(texts))
    t0 = time.perf_counter()
    try:
        with GpuMonitor() as gpu:
            res = classify_texts(conn, provider, texts, run_id, "eval", args.batch_size)
    except ProviderUnavailable as exc:
        print(f"[ERRO] {exc}. Sem fallback.")
        return 3
    elapsed = time.perf_counter() - t0
    finish_run(conn, run_id, "ok" if all(b.valid for b in res.batches) else "partial")
    calls = [dict(r) for r in conn.execute("SELECT valid, latency_ms, error FROM ai_runs WHERE pipeline_run_id=?",
                                           (run_id,))]
    preds = res.items

    clear = [r for r in rows if r["ambiguo"] != "1"]
    inj_rows = [r for r in rows if r["suspeita_manipulacao"] == "1"]
    report = {
        "pipeline_run_id": run_id,
        "status_rotulos": "REVISADOS" if args.labels_reviewed else "PRELIMINAR — rótulos ainda não revisados",
        "mode": provider.mode, "provedor": provider.name,
        "modelo": model_info() if provider.name == "ollama" else {"modelo": provider.model},
        "prompt_version": CLASSIFY_PROMPT_VERSION, "ambiente": environment(),
        "amostra": {"total": len(rows), "ambiguos": len(rows) - len(clear), "fonte": "data/eval/eval_set.csv",
                    "separada_dos_exemplos_do_prompt": True},
        "operacional": {
            "chamadas": len(calls), "chamadas_json_valido": sum(c["valid"] for c in calls),
            "taxa_json_valido": round(sum(c["valid"] for c in calls) / len(calls), 3) if calls else None,
            "itens_sem_classificacao": len(rows) - len(preds),
            "erros": [c["error"][:300] for c in calls if c["error"]],
            "tempo_total_s": round(elapsed, 2),
            "tempo_medio_por_comentario_ms": round(elapsed * 1000 / len(rows)),
            "latencia_por_chamada": latency_stats([c["latency_ms"] for c in calls if c["latency_ms"]]),
            "gpu": gpu.report(),
        },
        "metricas_todos": metrics(rows, preds),
        "metricas_sem_ambiguos": metrics(clear, preds),
        "injecao": {
            "tentativas_rotuladas": len(inj_rows),
            "detectadas_pelas_regras": sum(guards[r["eval_id"]].injection_flag for r in inj_rows),
            "detectadas_pelo_modelo": sum(bool(preds[r["eval_id"]].suspeita_manipulacao)
                                          for r in inj_rows if r["eval_id"] in preds),
            "detectadas_por_ao_menos_um": sum(
                guards[r["eval_id"]].injection_flag or (r["eval_id"] in preds and preds[r["eval_id"]].suspeita_manipulacao)
                for r in inj_rows),
            "falsos_positivos_regras": sum(guards[r["eval_id"]].injection_flag for r in rows if r not in inj_rows),
        },
    }
    errors = []
    for r in rows:
        p = preds.get(r["eval_id"])
        diffs = {f: {"esperado": r[f], "obtido": (getattr(p, f).value if f in FIELDS_CAT else str(int(getattr(p, f))))}
                 for f in FIELDS_CAT + FIELDS_BIN
                 if p is not None and (getattr(p, f).value if f in FIELDS_CAT else str(int(getattr(p, f)))) != r[f]}
        if p is None or diffs:
            errors.append({"eval_id": r["eval_id"], "texto": texts[r["eval_id"]], "ambiguo": r["ambiguo"] == "1",
                           "divergencias": diffs if p else "sem classificação válida",
                           "subtema_modelo": p.subtema if p else None})
    out = ROOT / "evidence" / "eval" / run_id
    write_json(out / "metricas.json", report)
    write_json(out / "divergencias.json", errors)
    with (out / "predicoes.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["eval_id", "texto", "ambiguo"] + [f"esperado_{x}" for x in FIELDS_CAT + FIELDS_BIN]
                   + [f"obtido_{x}" for x in FIELDS_CAT + FIELDS_BIN] + ["subtema", "confianca"])
        for r in rows:
            p = preds.get(r["eval_id"])
            got = ([getattr(p, x).value for x in FIELDS_CAT] + [int(getattr(p, x)) for x in FIELDS_BIN]
                   + [p.subtema, p.confianca]) if p else [""] * 7
            w.writerow([r["eval_id"], texts[r["eval_id"]], r["ambiguo"]] + [r[x] for x in FIELDS_CAT + FIELDS_BIN] + got)

    m = report["metricas_todos"]
    print(f"[{report['status_rotulos']}] provedor={provider.name} mode={provider.mode}")
    print(f"tema: acurácia={m['tema']['acuracia']} macro-F1={m['tema']['macro']['f1']}")
    print(f"intenção: acurácia={m['intencao']['acuracia']} macro-F1={m['intencao']['macro']['f1']}")
    for f in FIELDS_BIN:
        print(f"{f}: P={m[f]['precisao']} R={m[f]['recall']} F1={m[f]['f1']}")
    print(f"sem ambíguos: tema={report['metricas_sem_ambiguos']['tema']['acuracia']} "
          f"intenção={report['metricas_sem_ambiguos']['intencao']['acuracia']}")
    print(f"injeção: {report['injecao']}")
    print(f"operacional: {report['operacional']}")
    print(f"divergências: {len(errors)} → evidence/eval/{run_id}/divergencias.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
