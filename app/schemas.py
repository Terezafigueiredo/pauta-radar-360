"""Taxonomia fechada e modelos Pydantic do Pauta Radar 360.

Toda saída de IA é validada contra estes modelos. Campos fora da taxonomia,
campos extras ou ids desconhecidos invalidam a resposta.
"""
from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Tema(str, Enum):
    LANCE_JOGO = "lance_jogo"                      # gols, chances, defesas, momentos da partida
    ARBITRAGEM_REGRAS = "arbitragem_regras"        # VAR, impedimento, regras
    ATLETA_PERFIL = "atleta_perfil"                # quem é, idade, clube, trajetória
    COMPETICOES_POS_COPA = "competicoes_pos_copa"  # ligas/campeonatos para acompanhar depois
    TATICA_ESCALACAO = "tatica_escalacao"          # esquema, substituições, escalação
    HISTORIA_MODALIDADE = "historia_modalidade"    # história do futebol feminino, recordes
    PRODUTOS_PATROCINIO = "produtos_patrocinio"    # camisa, produtos, marcas, onde comprar
    TRANSMISSAO = "transmissao"                    # áudio, imagem, narração, plataforma
    OUTRO = "outro"


class Intencao(str, Enum):
    DUVIDA = "duvida"
    PEDIDO_CONTEUDO = "pedido_conteudo"
    INTERESSE_COMERCIAL = "interesse_comercial"
    OPINIAO = "opiniao"
    TORCIDA = "torcida"
    RECLAMACAO = "reclamacao"
    SPAM = "spam"
    OUTRO = "outro"


class Sentimento(str, Enum):
    POSITIVO = "positivo"
    NEUTRO = "neutro"
    NEGATIVO = "negativo"


Mode = Literal["real", "simulado"]


class CommentForAI(BaseModel):
    """O que a IA recebe: só id local e texto já sanitizado. Sem autor, sem PII."""
    id: str = Field(pattern=r"^c\d{1,4}$")
    texto: str = Field(max_length=500)


class ClassificationItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^c\d{1,4}$")
    tema: Tema
    subtema: str = Field(default="", max_length=60)
    intencao: Intencao
    sentimento: Sentimento
    relevante: bool
    ironia: bool
    suspeita_manipulacao: bool
    confianca: float = Field(ge=0.0, le=1.0)


class ClassificationBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    itens: list[ClassificationItem]


class BatchValidationError(ValueError):
    """Resposta da IA não respeitou o contrato (schema ou ids)."""


def validate_batch(raw: str, expected_ids: list[str]) -> ClassificationBatch:
    """Valida a saída bruta da IA. Nunca executa nada: só faz parse de JSON."""
    try:
        batch = ClassificationBatch.model_validate_json(raw)
    except Exception as exc:  # pydantic.ValidationError ou JSON inválido
        raise BatchValidationError(f"schema inválido: {exc}") from exc
    got = [i.id for i in batch.itens]
    if len(got) != len(set(got)):
        raise BatchValidationError("ids duplicados na resposta")
    missing = set(expected_ids) - set(got)
    unknown = set(got) - set(expected_ids)
    if missing or unknown:
        raise BatchValidationError(
            f"ids divergentes: faltando={sorted(missing)} desconhecidos={sorted(unknown)}"
        )
    return batch


def json_schema_for_llm() -> dict:
    """JSON Schema enviado ao Ollama (structured outputs) para restringir a geração."""
    return ClassificationBatch.model_json_schema()


# ---------------------------------------------------------------------------
# Recomendações
# ---------------------------------------------------------------------------
import re as _re  # noqa: E402

EVIDENCE_ID = r"^cm-\d{4}$"
_ID_IN_TEXT = _re.compile(r"\bcm-\d{1,6}\b")
# Promessas/projeções quantitativas sem base (receita, audiência, crescimento futuro).
_QUANT_PROMISE = _re.compile(
    r"R\$\s?\d|\b(receita|faturamento|lucro|retorno financeiro)\b.{0,40}\d"
    r"|\b(vai|v[aã]o|ir[aá]|ir[aã]o|deve|devem|pode|podem|poder[aá]|tende|promete\w*|garant\w*|estim\w*|projet\w*)\b"
    r".{0,30}\b(aument\w*|cresc\w*|ger\w+|ating\w*|alcan[cç]\w*|multiplic\w*|dobr\w*|traz\w*)\b.{0,40}\d"
    r"|\b(aumentar[aá]|crescer[aá]|gerar[aá]|atingir[aá]|alcan[cç]ar[aá]|dobrar[aá]|trar[aá])\b.{0,40}\d",
    _re.IGNORECASE)
# Fatores do motor são PONTOS 0–100; apresentá-los como "%" engana o leitor.
_FACTOR_AS_PERCENT = _re.compile(
    r"\b(demanda|crescimento|inten[cç][aã]o|cobertura|lacuna|score)\b[^.\n]{0,25}?\d+(?:[.,]\d+)?\s?%",
    _re.IGNORECASE)


class AplicacaoComercial(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fundamentada: bool
    texto: str = Field(max_length=500)


class Recommendation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tema: Tema
    resumo: str = Field(min_length=10, max_length=600)
    evidencias_ids: list[str] = Field(min_length=3, max_length=8)
    justificativa: str = Field(min_length=10, max_length=900)
    proposta_editorial: str = Field(min_length=10, max_length=900)
    aplicacao_comercial: AplicacaoComercial
    estrategia_retencao: str = Field(min_length=10, max_length=700)
    limitacoes: list[str] = Field(min_length=1, max_length=6)
    verificar: list[str] = Field(min_length=1, max_length=6)
    proxima_acao: str = Field(min_length=5, max_length=400)


class RecommendationValidationError(ValueError):
    """Recomendação violou o contrato (schema, evidências, tema ou promessas sem base)."""


COMMERCIAL_INSUFFICIENT = "Não há evidências suficientes para uma recomendação comercial."


def _all_text(rec: Recommendation) -> str:
    parts = [rec.resumo, rec.justificativa, rec.proposta_editorial, rec.aplicacao_comercial.texto,
             rec.estrategia_retencao, rec.proxima_acao, *rec.limitacoes, *rec.verificar]
    return "\n".join(parts)


def validate_recommendation(raw: str, *, tema: str, authorized_ids: set[str],
                            commercial_ids: set[str]) -> Recommendation:
    """Valida a recomendação. Nada é executado: apenas parse e checagens."""
    try:
        rec = Recommendation.model_validate_json(raw)
    except Exception as exc:  # noqa: BLE001
        raise RecommendationValidationError(f"schema inválido: {exc}") from exc
    if rec.tema.value != tema:
        raise RecommendationValidationError(f"tema divergente: esperado {tema}, recebido {rec.tema.value}")
    ids = rec.evidencias_ids
    if len(ids) != len(set(ids)):
        raise RecommendationValidationError("evidências duplicadas")
    bad = [i for i in ids if i not in authorized_ids]   # lista autorizada é o controle (não o formato)
    if bad:
        raise RecommendationValidationError(f"IDs de evidência inexistentes ou não autorizados: {bad}")
    text_ids = set(_ID_IN_TEXT.findall(_all_text(rec))) - authorized_ids
    if text_ids:
        raise RecommendationValidationError(f"texto cita IDs não autorizados: {sorted(text_ids)}")
    if rec.aplicacao_comercial.fundamentada and not (set(ids) & commercial_ids):
        raise RecommendationValidationError(
            "aplicação comercial marcada como fundamentada sem evidência de interesse comercial citada")
    text = _all_text(rec)
    m = _QUANT_PROMISE.search(text)
    if m:
        raise RecommendationValidationError(f"promessa quantitativa sem base: '{m.group(0)}'")
    m = _FACTOR_AS_PERCENT.search(text)
    if m:
        raise RecommendationValidationError(
            f"fator do motor apresentado como percentual: '{m.group(0)}' (fatores são pontos de 0 a 100)")
    return rec


def recommendation_json_schema() -> dict:
    return Recommendation.model_json_schema()
