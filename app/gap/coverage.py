"""Cobertura editorial (metodologia transparente).

Para cada tema:
  - item do catálogo cujo tema PRINCIPAL (primeiro da lista) é o tema → peso 1,0
  - item que cita o tema como SECUNDÁRIO → peso 0,5
  - cobertura = 100 × min(1, soma_dos_pesos / SATURACAO), com SATURACAO = 5

Ou seja, 5 conteúdos dedicados (ou equivalente) = tema considerado coberto (100).

IMPORTANTE: a cobertura é medida apenas no CATÁLOGO FICTÍCIO deste protótipo. Cobertura
zero NÃO prova que falte conteúdo sobre o tema em um acervo real; indica apenas que o
catálogo analisado não contém itens correspondentes e que isso precisa ser verificado.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

SATURATION = 5.0
PRIMARY_WEIGHT = 1.0
SECONDARY_WEIGHT = 0.5
DISCLAIMER = ("Cobertura medida apenas no catálogo fictício do protótipo; ausência aqui não prova "
              "ausência de conteúdo em um acervo real — verificar com a equipe editorial.")


def load_catalog_file(path: Path) -> list[dict]:
    return json.loads(path.read_text(encoding="utf-8"))["itens"]


def persist_catalog(conn: sqlite3.Connection, items: list[dict]) -> int:
    conn.executemany(
        "INSERT OR REPLACE INTO catalog_items(id,title,type,topics,keywords,is_synthetic) VALUES (?,?,?,?,?,1)",
        [(c["id"], c["titulo"], c["tipo"], json.dumps(c["temas"], ensure_ascii=False),
          json.dumps(c["palavras_chave"], ensure_ascii=False)) for c in items])
    conn.commit()
    return len(items)


def catalog_from_db(conn: sqlite3.Connection) -> list[dict]:
    return [{"id": r["id"], "titulo": r["title"], "tipo": r["type"], "temas": json.loads(r["topics"]),
             "palavras_chave": json.loads(r["keywords"])}
            for r in conn.execute("SELECT * FROM catalog_items ORDER BY id")]


def coverage(topic: str, catalog: list[dict]) -> dict:
    matched = []
    for item in catalog:
        temas = item["temas"]
        if not temas or topic not in temas:
            continue
        weight = PRIMARY_WEIGHT if temas[0] == topic else SECONDARY_WEIGHT
        matched.append({"id": item["id"], "titulo": item["titulo"], "tipo": item["tipo"], "peso": weight})
    total = sum(m["peso"] for m in matched)
    value = 100.0 * min(1.0, total / SATURATION)
    return {"cobertura": round(value, 1), "soma_pesos": total, "itens": matched,
            "metodo": f"100 × min(1, soma_pesos / {SATURATION:g}); principal=1,0, secundário=0,5",
            "aviso": DISCLAIMER}
