"""Limpeza, normalização, deduplicação e tratamento de dados pessoais."""
from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from dataclasses import dataclass

from app.ai.guard import _fold, pseudonymize_author, sanitize

MAX_LEN = 500
_WS = re.compile(r"\s+")
# Só letras: dígitos repetidos (telefones como 99999-0000) nunca são colapsados.
_REPEAT = re.compile(r"([^\W\d_])\1{3,}")   # "kkkkkkk" -> "kkk", "GOOOOOOL" -> "GOOOL"
_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def basic_normalize(text: str) -> str:
    text = unicodedata.normalize("NFC", text)
    text = "".join(ch for ch in text if unicodedata.category(ch)[0] != "C" or ch in "\n\t")
    return _WS.sub(" ", text).strip()


def collapse_repeats(text: str) -> str:
    return _REPEAT.sub(lambda m: m.group(1) * 3, text)


def normalize(text: str) -> str:
    return collapse_repeats(basic_normalize(text))[:MAX_LEN]


def dedup_key(text: str) -> str:
    return _NON_ALNUM.sub(" ", _fold(text)).strip()


@dataclass
class CleanComment:
    id: str
    match_id: str
    minute: int
    author_hash: str
    text: str
    dedup_key: str
    pii_types: list[str]
    injection_rules: list[int]
    is_flood: bool
    scenario: str | None

    @property
    def injection_flag(self) -> bool:
        return bool(self.injection_rules)


def clean_rows(rows: list[dict], salt: str) -> list[CleanComment]:
    """rows: dicts com comment_id, match_id, minute, author, text, scenario."""
    seen_author_key: set[tuple[str, str]] = set()
    out: list[CleanComment] = []
    for r in rows:
        # PII é mascarada ANTES de qualquer transformação que altere o texto.
        g = sanitize(basic_normalize(r["text"]))
        g.text = normalize(g.text)
        author_hash = pseudonymize_author(r["author"], salt)
        key = dedup_key(g.text)
        flood = (author_hash, key) in seen_author_key
        seen_author_key.add((author_hash, key))
        out.append(CleanComment(
            id=r["comment_id"], match_id=r["match_id"], minute=int(r["minute"]),
            author_hash=author_hash, text=g.text, dedup_key=key, pii_types=g.pii_found,
            injection_rules=g.injection_rules, is_flood=flood, scenario=r.get("scenario"),
        ))
    return out


def persist(conn: sqlite3.Connection, comments: list[CleanComment], match_title: str) -> None:
    match_ids = {c.match_id for c in comments}
    for mid in match_ids:
        conn.execute("INSERT OR IGNORE INTO matches(id, title, is_synthetic) VALUES (?,?,1)", (mid, match_title))
    conn.executemany(
        """INSERT OR REPLACE INTO comments(id, match_id, minute, author_hash, text_sanitized, dedup_key,
           pii_removed, pii_types, injection_flag, injection_rules, is_flood, scenario, is_synthetic)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,1)""",
        [(c.id, c.match_id, c.minute, c.author_hash, c.text, c.dedup_key, int(bool(c.pii_types)),
          json.dumps(c.pii_types), int(c.injection_flag), json.dumps(c.injection_rules),
          int(c.is_flood), c.scenario) for c in comments],
    )
    conn.commit()


def unique_for_ai(comments: list[CleanComment]) -> dict[str, list[CleanComment]]:
    """Agrupa por texto normalizado: cada texto distinto vai uma única vez à IA.
    Flood (mesmo autor repetindo) não é enviado."""
    groups: dict[str, list[CleanComment]] = {}
    for c in comments:
        if c.is_flood:
            continue
        groups.setdefault(c.dedup_key, []).append(c)
    return groups
