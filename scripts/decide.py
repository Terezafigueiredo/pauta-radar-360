"""Registro da DECISÃO HUMANA sobre uma oportunidade (e atualização das evidências).

Listar pendentes:  uv run python scripts/decide.py --listar
Decidir:           uv run python scripts/decide.py --id 42 --decisao aprovada \
                       --responsavel "Seu nome ou função" --justificativa "Motivo da decisão"
"""
from __future__ import annotations

import argparse
import json
import sys

from _common import ROOT, settings, write_json

from app.approval import DecisionError, decide
from app.db import connect
from app.export import bundle


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--listar", action="store_true")
    ap.add_argument("--id", type=int)
    ap.add_argument("--decisao", choices=["aprovada", "rejeitada"])
    ap.add_argument("--responsavel")
    ap.add_argument("--justificativa")
    a = ap.parse_args()
    conn = connect(settings.db_path)
    last = conn.execute("SELECT id FROM pipeline_runs WHERE kind='gap' ORDER BY started_at DESC, id DESC LIMIT 1").fetchone()
    if last is None:
        print("Nenhuma execução do motor Gap encontrada.")
        return 1
    gap_id = last[0]
    if a.listar or a.id is None:
        print(f"Execução {gap_id} — oportunidades:")
        for r in conn.execute("SELECT id, rank, topic, priority_score, status, eligible, "
                              "recommendation_json IS NOT NULL AS tem_rec FROM opportunities "
                              "WHERE pipeline_run_id=? ORDER BY eligible DESC, rank", (gap_id,)):
            print(f"  id={r['id']:>4}  #{r['rank'] or '-':<2} {r['topic']:<22} score={r['priority_score']:>5}  "
                  f"{r['status']:<9} elegível={'sim' if r['eligible'] else 'não'}  recomendação={'sim' if r['tem_rec'] else 'não'}")
        return 0
    try:
        d = decide(conn, a.id, a.decisao, a.responsavel, a.justificativa)
    except DecisionError as exc:
        print(f"[RECUSADO {exc.code}] {exc}")
        return 4
    print(json.dumps(d, ensure_ascii=False, indent=2))
    # atualiza evidências da execução à qual a oportunidade pertence
    opp_run = conn.execute("SELECT pipeline_run_id FROM opportunities WHERE id=?", (a.id,)).fetchone()[0]
    for folder in (ROOT / "evidence" / "pipeline").glob("*"):
        meta = folder / "meta.json"
        if meta.exists() and opp_run in json.loads(meta.read_text("utf-8"))["gap_runs_por_minuto"].values():
            decs = [dict(r) for r in conn.execute(
                "SELECT d.*, o.topic, o.priority_score, o.rank, o.pipeline_run_id FROM decisions d "
                "JOIN opportunities o ON o.id=d.opportunity_id ORDER BY d.id")]
            write_json(folder / "decisoes.json", {"status": "decisões humanas registradas", "decisoes": decs,
                                                  "publicacao_automatica": False})
            write_json(folder / "pacote_final.json", bundle(conn, json.loads(meta.read_text("utf-8"))["gap_run_final"]))
            print(f"Evidências atualizadas em evidence/pipeline/{folder.name}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
