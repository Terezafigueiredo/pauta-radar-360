"""Classificação semântica em lotes, com validação, retry e auditoria completa.

Fluxo por lote: provedor → saída bruta → validação Pydantic + ids → (1 retry com
correção) → persistência. Toda chamada, válida ou não, fica registrada em ai_runs.
Se o provedor cair, o erro é propagado: NÃO há troca silenciosa para o simulado.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field

from app import audit
from app.ai.base import LLMProvider, ProviderUnavailable
from app.ai.prompts import CLASSIFY_PROMPT_VERSION, build_correction
from app.radar.cleaning import CleanComment, unique_for_ai
from app.schemas import BatchValidationError, ClassificationItem, CommentForAI, validate_batch

MAX_ATTEMPTS = 2


@dataclass
class BatchOutcome:
    keys: list[str]
    valid: bool
    attempts: int
    latency_ms_total: int
    errors: list[str] = field(default_factory=list)
    ai_run_id: int | None = None


@dataclass
class ClassifyResult:
    pipeline_run_id: str
    items: dict[str, ClassificationItem]          # chave -> classificação validada
    item_run: dict[str, int]                      # chave -> ai_run_id que a produziu
    batches: list[BatchOutcome]


def start_run(conn: sqlite3.Connection, provider: LLMProvider, kind: str, n_inputs: int) -> str:
    return audit.start_run(conn, kind, provider.name, provider.model, provider.mode,
                           CLASSIFY_PROMPT_VERSION, n_inputs)


finish_run = audit.finish_run


def _log_call(conn, run_id, kind, provider, attempt, batch, raw, valid, error, latency, meta) -> int:
    return audit.log_ai_call(conn, run_id=run_id, kind=kind, provider=provider,
                             prompt_version=CLASSIFY_PROMPT_VERSION, attempt=attempt,
                             input_obj=[c.model_dump() for c in batch], raw=raw, valid=valid,
                             error=error, latency_ms=latency, meta=meta)


def classify_texts(conn: sqlite3.Connection, provider: LLMProvider, texts: dict[str, str],
                   run_id: str, kind: str, batch_size: int) -> ClassifyResult:
    """texts: chave -> texto sanitizado. Devolve classificações validadas por chave."""
    keys = list(texts)
    result = ClassifyResult(run_id, {}, {}, [])
    for start in range(0, len(keys), batch_size):
        chunk = keys[start:start + batch_size]
        local = {f"c{i + 1}": k for i, k in enumerate(chunk)}
        batch = [CommentForAI(id=lid, texto=texts[k]) for lid, k in local.items()]
        outcome = BatchOutcome(keys=chunk, valid=False, attempts=0, latency_ms_total=0)
        correction, previous_raw = None, None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            outcome.attempts = attempt
            try:
                resp = provider.classify(batch, correction=correction, previous_raw=previous_raw)
            except ProviderUnavailable as exc:
                _log_call(conn, run_id, kind, provider, attempt, batch, None, False, str(exc), None, None)
                finish_run(conn, run_id, "failed")
                raise
            outcome.latency_ms_total += resp.latency_ms
            try:
                parsed = validate_batch(resp.raw, list(local))
            except BatchValidationError as exc:
                outcome.errors.append(str(exc)[:500])
                _log_call(conn, run_id, kind, provider, attempt, batch, resp.raw, False, str(exc)[:2000],
                          resp.latency_ms, resp.meta)
                correction, previous_raw = build_correction(str(exc)), resp.raw
                continue
            ai_run_id = _log_call(conn, run_id, kind, provider, attempt, batch, resp.raw, True, None,
                                  resp.latency_ms, resp.meta)
            outcome.valid, outcome.ai_run_id = True, ai_run_id
            for item in parsed.itens:
                key = local[item.id]
                result.items[key] = item
                result.item_run[key] = ai_run_id
            break
        result.batches.append(outcome)
    return result


def classify_comments(conn: sqlite3.Connection, provider: LLMProvider, comments: list[CleanComment],
                      batch_size: int) -> ClassifyResult:
    """Classifica comentários de uma partida: textos únicos vão uma vez à IA; o
    resultado é replicado para todos os comentários idênticos (exceto flood)."""
    groups = unique_for_ai(comments)
    texts = {key: group[0].text for key, group in groups.items()}
    run_id = start_run(conn, provider, "classify", len(texts))
    res = classify_texts(conn, provider, texts, run_id, "classify", batch_size)
    rows = []
    for key, item in res.items.items():
        for c in groups[key]:
            rows.append((c.id, res.item_run[key], run_id, item.tema.value, item.subtema, item.intencao.value,
                         item.sentimento.value, int(item.relevante), int(item.ironia),
                         int(item.suspeita_manipulacao), item.confianca, provider.mode))
    conn.executemany(
        """INSERT INTO classifications(comment_id, ai_run_id, pipeline_run_id, tema, subtema, intencao,
           sentimento, relevante, ironia, suspeita_manipulacao, confianca, mode)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""", rows)
    finish_run(conn, run_id, "ok" if all(b.valid for b in res.batches) else "partial")
    return res
