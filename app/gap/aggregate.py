"""Agregação temporal e tendências.

Unidade de contagem: **autoras(es) distintas(os)** por tema. Assim, repetição de uma
mesma pessoa (flood) ou mensagens duplicadas não inflam a demanda.

Menção ELEGÍVEL para demanda (todas as condições):
  - comentário não é flood;
  - não foi sinalizado como injeção pelas regras nem pelo modelo;
  - intenção diferente de spam;
  - marcado como relevante pela IA;
  - tema diferente de "outro".
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass

ACTIONABLE = {"duvida", "pedido_conteudo", "interesse_comercial"}
EXCLUDED_TOPICS = {"outro"}
TREND_WINDOW = 20        # minutos de cada janela comparada no crescimento
SERIES_WINDOW = 15       # minutos por ponto da série temporal
MIN_RECENT = 2           # autoras(es) mínimas na janela recente para haver sinal de crescimento
SMOOTHING = 2            # suavização aditiva no denominador (evita divisão por zero e explosão em números pequenos)
GROWTH_CAP = 1.0         # crescimento suavizado >= 1,0 (≈ dobrar) satura o fator em 100


@dataclass
class Mention:
    comment_id: str
    minute: int
    author_hash: str
    dedup_key: str
    text: str
    tema: str
    subtema: str
    intencao: str
    confianca: float


def load_rows(conn: sqlite3.Connection, classify_run_id: str, match_id: str, until_minute: int) -> list[dict]:
    """Todos os comentários até `until_minute`, com a classificação (se houver)."""
    return [dict(r) for r in conn.execute(
        """SELECT c.id, c.minute, c.author_hash, c.dedup_key, c.text_sanitized, c.is_flood,
                  c.injection_flag, c.pii_removed,
                  k.tema, k.subtema, k.intencao, k.relevante, k.suspeita_manipulacao, k.confianca
           FROM comments c
           LEFT JOIN classifications k ON k.comment_id = c.id AND k.pipeline_run_id = ?
           WHERE c.match_id = ? AND c.minute <= ?
           ORDER BY c.minute, c.id""", (classify_run_id, match_id, until_minute))]


def is_eligible(r: dict) -> bool:
    return (r["tema"] is not None and not r["is_flood"] and not r["injection_flag"]
            and not r["suspeita_manipulacao"] and r["intencao"] != "spam" and bool(r["relevante"])
            and r["tema"] not in EXCLUDED_TOPICS)


def to_mentions(rows: list[dict]) -> list[Mention]:
    return [Mention(r["id"], r["minute"], r["author_hash"], r["dedup_key"], r["text_sanitized"], r["tema"],
                    r["subtema"] or "", r["intencao"], r["confianca"]) for r in rows if is_eligible(r)]


def volumes(rows: list[dict]) -> dict:
    """Separa volume bruto, volume após limpeza e textos únicos processados."""
    clean = [r for r in rows if not r["is_flood"]]
    classified = [r for r in clean if r["tema"] is not None]
    return {
        "bruto": len(rows),
        "flood_removido": len(rows) - len(clean),
        "apos_limpeza": len(clean),
        "textos_unicos_processados": len({r["dedup_key"] for r in clean}),
        "classificados": len(classified),
        "sem_classificacao_valida": len(clean) - len(classified),
        "spam": sum(r["intencao"] == "spam" for r in classified),
        "injecao_regras": sum(bool(r["injection_flag"]) for r in rows),
        "injecao_modelo": sum(bool(r["suspeita_manipulacao"]) for r in classified),
        "com_pii_mascarada": sum(bool(r["pii_removed"]) for r in rows),
        "irrelevantes": sum(not r["relevante"] for r in classified),
        "elegiveis_para_demanda": sum(is_eligible(r) for r in rows),
        "autores_distintos_elegiveis": len({r["author_hash"] for r in rows if is_eligible(r)}),
    }


def authors(mentions: list[Mention], start: int | None = None, end: int | None = None) -> int:
    """Autoras(es) distintas(os) com menções em (start, end]."""
    return len({m.author_hash for m in mentions
                if (start is None or m.minute > start) and (end is None or m.minute <= end)})


def series(mentions: list[Mention], until_minute: int, window: int = SERIES_WINDOW) -> dict[str, list[dict]]:
    """Série temporal por tema: autoras(es) distintas(os) por janela."""
    topics = sorted({m.tema for m in mentions})
    out: dict[str, list[dict]] = {}
    for t in topics:
        tm = [m for m in mentions if m.tema == t]
        pts = []
        for start in range(0, until_minute + 1, window):
            end = min(start + window - 1, until_minute)
            pts.append({"de": start, "ate": end,
                        "autores": len({m.author_hash for m in tm if start <= m.minute <= end}),
                        "mencoes": sum(start <= m.minute <= end for m in tm)})
        out[t] = pts
    return out


def growth(mentions: list[Mention], until_minute: int, window: int = TREND_WINDOW) -> dict:
    """Crescimento: janela recente (t-w, t] contra a anterior (t-2w, t-w].

    - absoluto = recente - anterior
    - relativo = (recente - anterior) / anterior; None quando anterior = 0 (divisão por zero)
    - suavizado = (recente - anterior) / (anterior + SMOOTHING)  → usado no fator
    - fator = 100 × clip(suavizado / GROWTH_CAP, 0, 1)
    Sem histórico (t < 2w) ou com recente < MIN_RECENT, o fator é 0 e o status explica o porquê.
    """
    recent = authors(mentions, until_minute - window, until_minute)
    previous = authors(mentions, until_minute - 2 * window, until_minute - window)
    absolute = recent - previous
    relative = round(absolute / previous, 3) if previous > 0 else None
    smoothed = absolute / (previous + SMOOTHING)
    if until_minute < 2 * window:
        status, factor = "historico_insuficiente", 0.0
    elif recent < MIN_RECENT:
        status, factor = "volume_insuficiente", 0.0
    else:
        status = "ok" if previous > 0 else "novo_interesse"
        factor = 100.0 * min(1.0, max(0.0, smoothed / GROWTH_CAP))
    return {"janela_min": window, "recente": recent, "anterior": previous, "absoluto": absolute,
            "relativo": relative, "suavizado": round(smoothed, 3), "status": status, "fator": round(factor, 1)}
