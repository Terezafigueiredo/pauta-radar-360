"""Construtor de cenários controlados para testes do motor Gap (sem IA)."""
from __future__ import annotations

import json

from app import audit
from app.gap.coverage import persist_catalog

MATCH = "m-teste"


class _P:
    name, model, mode = "scripted", "fake", "real"


def comment(cid, minute, author, tema, intencao="duvida", relevante=True, text=None, flood=False,
            injection=False, suspeita=False):
    return dict(id=cid, minute=minute, author=author, tema=tema, intencao=intencao, relevante=relevante,
                text=text or f"texto {cid}", flood=flood, injection=injection, suspeita=suspeita)


def build(conn, comments: list[dict], catalog: list[dict] | None = None, mode: str = "real") -> str:
    conn.execute("INSERT OR IGNORE INTO matches(id,title) VALUES (?, 'teste')", (MATCH,))
    p = _P()
    p.mode = mode
    run = audit.start_run(conn, "classify", p.name, p.model, mode, "classify-v1", len(comments))
    ai = audit.log_ai_call(conn, run_id=run, kind="classify", provider=p, prompt_version="classify-v1", attempt=1,
                           input_obj=[], raw="{}", valid=True, error=None, latency_ms=1, meta=None)
    for c in comments:
        conn.execute(
            """INSERT INTO comments(id,match_id,minute,author_hash,text_sanitized,dedup_key,is_flood,
               injection_flag,is_synthetic) VALUES (?,?,?,?,?,?,?,?,1)""",
            (c["id"], MATCH, c["minute"], c["author"], c["text"], c["text"].lower(), int(c["flood"]),
             int(c["injection"])))
        conn.execute(
            """INSERT INTO classifications(comment_id,ai_run_id,pipeline_run_id,tema,subtema,intencao,sentimento,
               relevante,ironia,suspeita_manipulacao,confianca,mode) VALUES (?,?,?,?,'',?,'neutro',?,0,?,0.9,?)""",
            (c["id"], ai, run, c["tema"], c["intencao"], int(c["relevante"]), int(c["suspeita"]), mode))
    persist_catalog(conn, catalog if catalog is not None else [])
    audit.finish_run(conn, run, "ok")
    return run


def cat_item(iid, temas):
    return {"id": iid, "titulo": f"item {iid}", "tipo": "video", "temas": temas, "palavras_chave": []}


def popular_vs_emergent() -> tuple[list[dict], list[dict]]:
    """Tema popular (12 autores, estável, 6 itens de catálogo) × emergente (6 autores, crescendo, sem catálogo)."""
    cs = []
    for i in range(12):   # popular: distribuído no jogo todo, opinião
        cs.append(comment(f"p{i}", 5 + i * 7, f"ap{i}", "lance_jogo", "opiniao"))
    for i in range(6):    # emergente: concentrado no fim, dúvidas
        cs.append(comment(f"e{i}", 78 + i * 3, f"ae{i}", "competicoes_pos_copa", "duvida"))
    catalog = [cat_item(f"c{i}", ["lance_jogo"]) for i in range(6)]
    return cs, catalog


def rec_json(tema="competicoes_pos_copa", ids=("e5", "e4", "e3"), fundamentada=False, **over) -> str:
    rec = {
        "tema": tema, "resumo": "Interesse em acompanhar ligas depois da Copa.", "evidencias_ids": list(ids),
        "justificativa": "Dúvidas recorrentes e crescentes sem conteúdo correspondente no catálogo.",
        "proposta_editorial": "Guia explicando como acompanhar campeonatos femininos.",
        "aplicacao_comercial": {"fundamentada": fundamentada,
                                "texto": "Não há evidências suficientes para uma recomendação comercial."},
        "estrategia_retencao": "Convidar o público a seguir a cobertura das ligas.",
        "limitacoes": ["Dados fictícios."], "verificar": ["Calendário das competições."],
        "proxima_acao": "Validar a pauta com a equipe editorial.",
    }
    rec.update(over)
    return json.dumps(rec, ensure_ascii=False)
