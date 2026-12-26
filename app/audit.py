"""Registro de auditoria: execuções (pipeline_runs) e chamadas à IA (ai_runs)."""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def start_run(conn: sqlite3.Connection, kind: str, provider: str, model: str, mode: str,
              prompt_version: str, n_inputs: int) -> str:
    run_id = f"{datetime.now(timezone.utc):%Y%m%d-%H%M%S}-{kind}-{uuid.uuid4().hex[:6]}"
    conn.execute(
        "INSERT INTO pipeline_runs(id, kind, provider, model, mode, prompt_version, started_at, n_inputs)"
        " VALUES (?,?,?,?,?,?,?,?)",
        (run_id, kind, provider, model, mode, prompt_version, now_iso(), n_inputs))
    conn.commit()
    return run_id


def finish_run(conn: sqlite3.Connection, run_id: str, status: str) -> None:
    conn.execute("UPDATE pipeline_runs SET finished_at=?, status=? WHERE id=?", (now_iso(), status, run_id))
    conn.commit()


def log_ai_call(conn: sqlite3.Connection, *, run_id: str, kind: str, provider, prompt_version: str,
                attempt: int, input_obj, raw: str | None, valid: bool, error: str | None,
                latency_ms: int | None, meta: dict | None) -> int:
    cur = conn.execute(
        """INSERT INTO ai_runs(pipeline_run_id, kind, provider, model, mode, prompt_version, attempt,
           input_json, raw_output, valid, error, latency_ms, meta_json, created_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (run_id, kind, provider.name, provider.model, provider.mode, prompt_version, attempt,
         json.dumps(input_obj, ensure_ascii=False), raw, int(valid), error, latency_ms,
         json.dumps(meta or {}), now_iso()))
    conn.commit()
    return int(cur.lastrowid)
