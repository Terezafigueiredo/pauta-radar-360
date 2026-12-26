"""SQLite: conexão e schema. Banco regenerável (fora do git)."""
from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS matches (
    id            TEXT PRIMARY KEY,
    title         TEXT NOT NULL,
    is_synthetic  INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS comments (
    id               TEXT PRIMARY KEY,
    match_id         TEXT NOT NULL REFERENCES matches(id),
    minute           INTEGER NOT NULL,
    author_hash      TEXT NOT NULL,              -- pseudonimizado; autor original não é salvo
    text_sanitized   TEXT NOT NULL,              -- após PII mascarada e normalização
    dedup_key        TEXT NOT NULL,
    pii_removed      INTEGER NOT NULL DEFAULT 0,
    pii_types        TEXT NOT NULL DEFAULT '[]',
    injection_flag   INTEGER NOT NULL DEFAULT 0, -- sinalizado pelas regras (guard)
    injection_rules  TEXT NOT NULL DEFAULT '[]',
    is_flood         INTEGER NOT NULL DEFAULT 0, -- repetição do mesmo autor
    scenario         TEXT,                       -- rótulo do gerador sintético (não vai para a IA)
    is_synthetic     INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS pipeline_runs (
    id              TEXT PRIMARY KEY,
    kind            TEXT NOT NULL,               -- classify | eval
    provider        TEXT NOT NULL,
    model           TEXT NOT NULL,
    mode            TEXT NOT NULL CHECK (mode IN ('real','simulado')),
    prompt_version  TEXT NOT NULL,
    started_at      TEXT NOT NULL,
    finished_at     TEXT,
    n_inputs        INTEGER,
    status          TEXT NOT NULL DEFAULT 'running'
);

CREATE TABLE IF NOT EXISTS ai_runs (               -- uma linha por chamada ao modelo
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    pipeline_run_id TEXT NOT NULL REFERENCES pipeline_runs(id),
    kind            TEXT NOT NULL,
    provider        TEXT NOT NULL,
    model           TEXT NOT NULL,
    mode            TEXT NOT NULL CHECK (mode IN ('real','simulado')),
    prompt_version  TEXT NOT NULL,
    attempt         INTEGER NOT NULL,
    input_json      TEXT NOT NULL,
    raw_output      TEXT,
    valid           INTEGER NOT NULL DEFAULT 0,
    error           TEXT,
    latency_ms      INTEGER,
    meta_json       TEXT,
    created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS classifications (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    comment_id            TEXT NOT NULL REFERENCES comments(id),
    ai_run_id             INTEGER NOT NULL REFERENCES ai_runs(id),
    pipeline_run_id       TEXT NOT NULL REFERENCES pipeline_runs(id),
    tema                  TEXT NOT NULL,
    subtema               TEXT NOT NULL,
    intencao              TEXT NOT NULL,
    sentimento            TEXT NOT NULL,
    relevante             INTEGER NOT NULL,
    ironia                INTEGER NOT NULL,
    suspeita_manipulacao  INTEGER NOT NULL,
    confianca             REAL NOT NULL,
    mode                  TEXT NOT NULL CHECK (mode IN ('real','simulado'))
);

CREATE TABLE IF NOT EXISTS catalog_items (
    id            TEXT PRIMARY KEY,
    title         TEXT NOT NULL,
    type          TEXT NOT NULL,
    topics        TEXT NOT NULL,              -- JSON
    keywords      TEXT NOT NULL,              -- JSON
    published_at  TEXT,
    is_synthetic  INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS opportunities (       -- uma linha por tema, por execução do motor Gap
    id                        INTEGER PRIMARY KEY AUTOINCREMENT,
    pipeline_run_id           TEXT NOT NULL REFERENCES pipeline_runs(id),   -- execução do Gap
    classify_run_id           TEXT NOT NULL REFERENCES pipeline_runs(id),   -- classificação usada
    match_id                  TEXT NOT NULL REFERENCES matches(id),
    until_minute              INTEGER NOT NULL,
    topic                     TEXT NOT NULL,
    rank                      INTEGER,                    -- posição entre elegíveis (NULL se inelegível)
    eligible                  INTEGER NOT NULL,
    ineligibility_reasons     TEXT NOT NULL DEFAULT '[]',
    priority_score            REAL NOT NULL,
    factors_json              TEXT NOT NULL,              -- valores brutos, fatores 0-100, pesos, fórmula
    coverage_json             TEXT NOT NULL,
    evidence_comment_ids      TEXT NOT NULL,
    recommendation_json       TEXT,
    recommendation_ai_run_id  INTEGER REFERENCES ai_runs(id),
    mode                      TEXT NOT NULL CHECK (mode IN ('real','simulado')),
    status                    TEXT NOT NULL DEFAULT 'pendente'
                              CHECK (status IN ('pendente','aprovada','rejeitada')),
    created_at                TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS decisions (             -- histórico imutável
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    opportunity_id  INTEGER NOT NULL REFERENCES opportunities(id),
    decision        TEXT NOT NULL CHECK (decision IN ('aprovada','rejeitada')),
    reviewer        TEXT NOT NULL,
    justification   TEXT NOT NULL,
    decided_at      TEXT NOT NULL
);

-- Defesa em profundidade: as regras de aprovação valem mesmo fora da API.
CREATE TRIGGER IF NOT EXISTS opp_nasce_pendente BEFORE INSERT ON opportunities
WHEN NEW.status <> 'pendente'
BEGIN SELECT RAISE(ABORT, 'oportunidade deve nascer pendente'); END;

CREATE TRIGGER IF NOT EXISTS opp_status_exige_decisao BEFORE UPDATE OF status ON opportunities
WHEN NEW.status <> OLD.status AND (
     OLD.status <> 'pendente'
  OR NOT EXISTS (SELECT 1 FROM decisions d WHERE d.opportunity_id = NEW.id AND d.decision = NEW.status))
BEGIN SELECT RAISE(ABORT, 'mudança de status exige decisão humana registrada e status pendente'); END;

CREATE TRIGGER IF NOT EXISTS opp_recomendacao_congelada BEFORE UPDATE OF recommendation_json ON opportunities
WHEN OLD.status <> 'pendente'
BEGIN SELECT RAISE(ABORT, 'recomendação não pode mudar após a decisão'); END;

CREATE TRIGGER IF NOT EXISTS decisao_so_se_pendente BEFORE INSERT ON decisions
WHEN (SELECT status FROM opportunities WHERE id = NEW.opportunity_id) IS NOT 'pendente'
BEGIN SELECT RAISE(ABORT, 'oportunidade inexistente ou já decidida'); END;

CREATE TRIGGER IF NOT EXISTS decisao_imutavel_upd BEFORE UPDATE ON decisions
BEGIN SELECT RAISE(ABORT, 'histórico de decisões é imutável'); END;

CREATE TRIGGER IF NOT EXISTS decisao_imutavel_del BEFORE DELETE ON decisions
BEGIN SELECT RAISE(ABORT, 'histórico de decisões é imutável'); END;
"""


def connect(path: Path | str) -> sqlite3.Connection:
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    # check_same_thread=False: a API usa a conexão em threads do servidor (uso local, baixo volume).
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn
