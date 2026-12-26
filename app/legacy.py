"""LEGACY: os sinais da partida reorganizados sob a ótica de retenção pós-Copa.

Não há IA nova nem dado novo aqui: a visão reaproveita a última execução do motor Gap
(fatores, cobertura, evidências), as recomendações já validadas (campo estrategia_retencao)
e as decisões humanas. O agrupamento de temas em "trilhas" é uma HIPÓTESE editorial,
explícita abaixo. Não existe medição de retenção: isso exigiria dados reais de audiência.
"""
from __future__ import annotations

import sqlite3

from app.briefing import topic_name
from app.export import evidence_rows, opportunity_view

# Hipótese: temas que indicam alguém querendo CONTINUAR acompanhando a modalidade depois da Copa.
TRAILS = [
    ("competicoes_pos_copa", "Onde continuar acompanhando",
     "Quem chegou pela Copa pergunta onde ver ligas, clubes e campeonatos depois dela."),
    ("atleta_perfil", "Conhecer as atletas",
     "Curiosidade sobre quem são as jogadoras, seus clubes e trajetórias: ponte para seguir atletas nos clubes."),
    ("historia_modalidade", "Entender a modalidade",
     "Perguntas sobre a história do futebol feminino: público novo construindo repertório."),
    ("arbitragem_regras", "Entender as regras",
     "Dúvidas de regra e VAR: base para séries do tipo “entenda a regra” para o público recém-chegado."),
]
ACTIONABLE = {"duvida", "pedido_conteudo"}

NOT_IMPLEMENTED = [
    "Medir retenção de verdade (retorno do público às próximas transmissões): exige dados reais de audiência.",
    "Alertas de próximas partidas e calendário das ligas: exige calendário real e licenciado.",
    "Ligar o Radar ao chat real e a um catálogo real.",
    "Acompanhar a evolução das trilhas ao longo de várias partidas (hoje há uma partida fictícia).",
]


def legacy_view(conn: sqlite3.Connection, gap_run_id: str) -> dict:
    rows = conn.execute("SELECT * FROM opportunities WHERE pipeline_run_id=?", (gap_run_id,)).fetchall()
    by_topic = {r["topic"]: opportunity_view(conn, r) for r in rows}
    trails = []
    for topic, title, why in TRAILS:
        o = by_topic.get(topic)
        if o is None:
            continue
        ev = evidence_rows(conn, o["id"])
        questions = [{"id": e["id"], "minuto": e["minute"], "intencao": e["intencao"], "texto": e["texto"]}
                     for e in ev if e["intencao"] in ACTIONABLE]
        rec = o["recommendation"]
        dec = conn.execute("SELECT decision, reviewer FROM decisions WHERE opportunity_id=? ORDER BY id LIMIT 1",
                           (o["id"],)).fetchone()
        trails.append({
            "tema": topic, "nome_tema": topic_name(topic), "trilha": title, "por_que": why,
            "opportunity_id": o["id"], "score": o["priority_score"], "rank": o["rank"], "elegivel": o["eligible"],
            "autores": o["brutos"]["autores"], "mencoes": o["brutos"]["mencoes"],
            "mencoes_acionaveis": o["brutos"]["mencoes_acionaveis"],
            "cobertura": o["fatores"]["cobertura"],
            "itens_catalogo": [i["titulo"] for i in o["coverage"]["itens"]],
            "perguntas_do_publico": questions,
            "estrategia_retencao_ia": rec["estrategia_retencao"] if rec else None,
            "proxima_acao_ia": rec["proxima_acao"] if rec else None,
            "status": o["status"], "decisao": dict(dec) if dec else None, "mode": o["mode"],
        })
    trails.sort(key=lambda t: (not t["elegivel"], -t["score"]))
    total_authors = conn.execute("SELECT COUNT(DISTINCT author_hash) FROM comments WHERE match_id=?",
                                 (rows[0]["match_id"],)).fetchone()[0] if rows else 0
    return {
        "gap_run_id": gap_run_id,
        "aviso": "DADOS FICTÍCIOS. Agrupamento das trilhas é hipótese editorial; não há medição de retenção.",
        "trilhas": trails,
        "totais": {
            "autores_com_sinal_de_continuidade_max": max((t["autores"] for t in trails), default=0),
            "perguntas_e_pedidos_nas_evidencias": sum(len(t["perguntas_do_publico"]) for t in trails),
            "trilhas_sem_cobertura": sum(1 for t in trails if t["cobertura"] == 0),
            "autores_na_partida": total_authors,
        },
        "nao_implementado": NOT_IMPLEMENTED,
    }
