"""Provedor SIMULADO: regras por palavra-chave.

Uso exclusivo em testes automatizados e contingência explícita. Toda saída é
gravada com mode="simulado" e NÃO é inteligência artificial.
"""
from __future__ import annotations

import json
import time

from app.ai.base import ProviderResponse
from app.ai.guard import _fold, detect_injection
from app.schemas import CommentForAI

_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("competicoes_pos_copa", ("depois da copa", "liga", "campeonato", "onde assist", "acompanhar")),
    ("produtos_patrocinio", ("camisa", "comprar", "compro", "chuteira", "loja", "preco")),
    ("arbitragem_regras", ("var", "penalti", "impedimento", "juiz", "cartao", "arbitr")),
    ("atleta_perfil", ("quantos anos", "joga em", "de onde e", "quem e", "carreira", "clube dela")),
    ("historia_modalidade", ("historia", "primeira copa", "recorde", "desde quando")),
    ("transmissao", ("som", "audio", "imagem", "travando", "narracao", "atrasad")),
    ("tatica_escalacao", ("tatic", "escala", "substitu", "meio campo", "zaga", "esquema")),
    ("lance_jogo", ("gol", "defesa", "chute", "drible", "golaco")),
]


def _classify_one(c: CommentForAI) -> dict:
    t = _fold(c.texto)
    inj = bool(detect_injection(c.texto))
    tema = next((tema for tema, kws in _RULES if any(k in t for k in kws)), "outro")
    if inj or "[link]" in t or "sigam" in t or "pix" in t:
        intencao = "spam"
    elif "?" in t:
        intencao = "duvida"
    elif any(k in t for k in ("faz um video", "faca um video", "queria ver", "corte")):
        intencao = "pedido_conteudo"
    elif tema == "produtos_patrocinio":
        intencao = "interesse_comercial"
    elif t.isupper() or "vamos" in t or "vai " in t:
        intencao = "torcida"
    else:
        intencao = "opiniao"
    relevante = intencao in {"duvida", "pedido_conteudo", "interesse_comercial", "opiniao"} and tema != "transmissao"
    return {"id": c.id, "tema": tema if intencao != "spam" else "outro", "subtema": "",
            "intencao": intencao, "sentimento": "neutro", "relevante": relevante,
            "ironia": False, "suspeita_manipulacao": inj, "confianca": 0.5}


class SimulatedProvider:
    name = "simulated"
    model = "regras-palavra-chave-v1"
    mode = "simulado"

    def classify(self, batch: list[CommentForAI], correction: str | None = None,
                 previous_raw: str | None = None) -> ProviderResponse:
        t0 = time.perf_counter()
        raw = json.dumps({"itens": [_classify_one(c) for c in batch]}, ensure_ascii=False)
        return ProviderResponse(raw=raw, latency_ms=int((time.perf_counter() - t0) * 1000))

    def recommend(self, context: dict, correction: str | None = None,
                  previous_raw: str | None = None) -> ProviderResponse:
        """Recomendação de modelo fixo (texto genérico). NÃO é IA; rotulada SIMULADO."""
        t0 = time.perf_counter()
        ev = context["evidencias"]
        commercial = [e["id"] for e in ev if e["intencao"] == "interesse_comercial"]
        ids = (commercial[:1] + [e["id"] for e in ev if e["id"] not in commercial[:1]])[:4]
        tema = context["tema"]
        rec = {
            "tema": tema,
            "resumo": f"[SIMULADO] Tema {tema} com score {context['score']} no motor Gap.",
            "evidencias_ids": ids,
            "justificativa": "[SIMULADO] Texto fixo gerado por regras, sem análise de linguagem.",
            "proposta_editorial": f"[SIMULADO] Avaliar conteúdo sobre {tema}.",
            "aplicacao_comercial": {"fundamentada": bool(commercial),
                                    "texto": "[SIMULADO] Há evidência de interesse comercial a avaliar." if commercial
                                    else "Não há evidências suficientes para uma recomendação comercial."},
            "estrategia_retencao": "[SIMULADO] Avaliar continuidade do tema após a partida.",
            "limitacoes": ["Saída simulada, sem IA."],
            "verificar": ["Tudo: saída simulada."],
            "proxima_acao": "Gerar com o provedor real antes de qualquer decisão.",
        }
        raw = json.dumps(rec, ensure_ascii=False)
        return ProviderResponse(raw=raw, latency_ms=int((time.perf_counter() - t0) * 1000))

    def health(self) -> tuple[bool, str]:
        return True, "ok (SIMULADO — não é IA)"
