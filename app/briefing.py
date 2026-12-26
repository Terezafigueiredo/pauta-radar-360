"""Briefing estratégico em Markdown de uma oportunidade (para a equipe editorial).

O conteúdo vem só do que já está no banco: fatores do motor, cobertura, evidências,
recomendação validada e decisão humana. Nada é gerado aqui por IA, e nada é publicado.
Textos de comentários e da IA são tratados como dados: caracteres de marcação são escapados.
"""
from __future__ import annotations

import re
import sqlite3

from app.audit import now_iso
from app.export import evidence_rows, opportunity_view
from app.gap.coverage import DISCLAIMER

TOPIC_NAMES = {
    "lance_jogo": "Lances do jogo", "arbitragem_regras": "Arbitragem e regras",
    "atleta_perfil": "Perfil de atletas", "competicoes_pos_copa": "Competições pós-Copa",
    "tatica_escalacao": "Tática e escalação", "historia_modalidade": "História da modalidade",
    "produtos_patrocinio": "Produtos e patrocínio", "transmissao": "Transmissão", "outro": "Outro",
}
INTENTS = {"duvida": "dúvida", "pedido_conteudo": "pedido de conteúdo", "interesse_comercial": "interesse comercial",
           "opiniao": "opinião", "torcida": "torcida", "reclamacao": "reclamação", "spam": "spam", "outro": "outro"}
_MD_SPECIAL = re.compile(r"([\\`*_\[\]<>|#])")


def md(text) -> str:
    """Escapa marcação Markdown/HTML e achata quebras de linha (texto não confiável vira texto literal)."""
    s = " ".join(str(text if text is not None else "").split())
    return _MD_SPECIAL.sub(r"\\\1", s)


def topic_name(topic: str) -> str:
    return TOPIC_NAMES.get(topic, topic)


def _fmt(x: float) -> str:
    return f"{x:.1f}".replace(".", ",")


def briefing_markdown(conn: sqlite3.Connection, opp_id: int) -> str:
    row = conn.execute("SELECT * FROM opportunities WHERE id=?", (opp_id,)).fetchone()
    if row is None:
        raise KeyError(opp_id)
    o = opportunity_view(conn, row)
    ev = evidence_rows(conn, opp_id)
    decisions = [dict(d) for d in conn.execute("SELECT * FROM decisions WHERE opportunity_id=? ORDER BY id", (opp_id,))]
    ai = None
    if o["recommendation_ai_run_id"]:
        ai = conn.execute("SELECT model, prompt_version, mode, latency_ms, attempt FROM ai_runs WHERE id=?",
                          (o["recommendation_ai_run_id"],)).fetchone()
    f, c, b = o["fatores"], o["contribuicoes"], o["brutos"]
    g = b["crescimento"]
    nome = topic_name(o["topic"])
    status = {"pendente": "RASCUNHO — aguardando decisão humana", "aprovada": "APROVADA para produção editorial",
              "rejeitada": "REJEITADA"}[o["status"]]

    L: list[str] = [f"# Briefing estratégico — {md(nome)}", ""]
    L += ["> **DADOS FICTÍCIOS.** Protótipo Pauta Radar 360. Os comentários, a partida "
          "e o catálogo são sintéticos. Este briefing não foi publicado e não autoriza publicação automática.", "",
          f"- **Status:** {status}",
          f"- **Opportunity Gap Score:** {_fmt(o['priority_score'])} / 100"
          + (f" · #{o['rank']} no ranking" if o["eligible"] else " · fora do ranking"),
          f"- **Minuto da análise:** {o['until_minute']}'",
          f"- **Modo da IA:** {'IA real' if o['mode'] == 'real' else 'SIMULADO'}", ""]
    if not o["eligible"]:
        L += ["**Inelegível:** " + md("; ".join(o["ineligibility_reasons"])), ""]
    if o["subtemas"]:
        L += ["**Subtemas identificados pela IA:** " + md(", ".join(o["subtemas"][:8])), ""]

    L += ["## Por que este score", "", "| Fator | Valor (0–100) | Pontos | Base |", "|---|---|---|---|",
          f"| Demanda | {_fmt(f['demanda'])} | +{_fmt(c['demanda'])} | {b['autores']} de {b['max_autores_entre_temas']} autores (máx. entre temas) |",
          f"| Crescimento | {_fmt(f['crescimento'])} | +{_fmt(c['crescimento'])} | {g['recente']} autores recentes × {g['anterior']} antes ({g['janela_min']} min) |",
          f"| Intenção | {_fmt(f['intencao'])} | +{_fmt(c['intencao'])} | {b['mencoes_acionaveis']}/{b['mencoes']} menções acionáveis |",
          f"| Lacuna no catálogo | {_fmt(100 - f['cobertura'])} | +{_fmt(c['lacuna'])} | cobertura {_fmt(f['cobertura'])}/100 |",
          "", f"Fórmula: {md(o['formula'])}. Os pesos são hipóteses de produto, não calibradas com dados reais.", ""]

    L += ["## Cobertura no catálogo fictício", ""]
    if o["coverage"]["itens"]:
        L += [f"- {md(i['tipo'])}: {md(i['titulo'])}" for i in o["coverage"]["itens"]]
    else:
        L += ["- Nenhum item do catálogo fictício cobre este tema (lacuna total)."]
    L += ["", f"_{md(DISCLAIMER)}_", ""]

    L += [f"## Evidências da audiência ({len(ev)})", ""]
    L += [f"- `{md(e['id'])}` · {e['minute']}' · {md(INTENTS.get(e['intencao'], e['intencao']))} — “{md(e['texto'])}”" for e in ev]
    L += [""]

    r = o["recommendation"]
    L += ["## Recomendação redigida pela IA (validada)", ""]
    if r is None:
        L += ["Ainda não há recomendação validada para esta oportunidade.", ""]
    else:
        com = r["aplicacao_comercial"]
        L += [f"**Resumo.** {md(r['resumo'])}", "",
              f"**Proposta editorial.** {md(r['proposta_editorial'])}", "",
              f"**Retenção pós-Copa.** {md(r['estrategia_retencao'])}", "",
              f"**Aplicação comercial** ({'com evidência de interesse comercial' if com['fundamentada'] else 'sem evidência suficiente'}). {md(com['texto'])}", "",
              f"**Justificativa.** {md(r['justificativa'])}", "",
              "**Limitações**", ""] + [f"- {md(x)}" for x in r["limitacoes"]] + \
             ["", "**Verificar antes de produzir**", ""] + [f"- [ ] {md(x)}" for x in r["verificar"]] + \
             ["", f"**Próxima ação.** {md(r['proxima_acao'])}", ""]

    L += ["## Decisão humana", ""]
    if decisions:
        d = decisions[0]
        L += [f"- **{md(d['decision'].upper())}** por {md(d['reviewer'])} em {md(d['decided_at'])}",
              f"- Justificativa: “{md(d['justification'])}”", "- Decisão imutável (registrada em `decisions`)."]
    else:
        L += ["- Pendente. Aprovar ou rejeitar no dashboard (aba Oportunidades), com nome e justificativa."]
    L += [""]

    L += ["## Rastreabilidade", "",
          f"- Execução do motor Gap: `{md(o['pipeline_run_id'])}`",
          f"- Classificação usada: `{md(o['classify_run_id'])}`",
          f"- Oportunidade: #{o['id']} · partida `{md(o['match_id'])}`"]
    if ai is not None:
        L += [f"- Recomendação: ai\\_run #{o['recommendation_ai_run_id']} · modelo `{md(ai['model'])}` · "
              f"prompt `{md(ai['prompt_version'])}` · tentativa {ai['attempt']} · {ai['latency_ms']} ms"]
    L += ["", "---", f"_Gerado pelo Pauta Radar 360 em {md(now_iso())} a partir do banco local. "
          "Os números vêm do motor determinístico; a IA apenas redigiu a recomendação._", ""]
    return "\n".join(L)
