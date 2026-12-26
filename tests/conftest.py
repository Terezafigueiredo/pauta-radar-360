from __future__ import annotations

import json

import pytest

from app.ai.base import ProviderResponse, ProviderUnavailable
from app.db import connect


@pytest.fixture
def conn():
    c = connect(":memory:")
    yield c
    c.close()


def valid_item(cid: str, **over) -> dict:
    item = {"id": cid, "tema": "lance_jogo", "subtema": "", "intencao": "opiniao", "sentimento": "neutro",
            "relevante": True, "ironia": False, "suspeita_manipulacao": False, "confianca": 0.9}
    item.update(over)
    return item


class ScriptedProvider:
    """Provedor falso: devolve respostas pré-definidas em sequência (por chamada)."""
    name = "scripted"
    model = "fake"
    mode = "real"

    def __init__(self, responses: list):
        self.responses = list(responses)
        self.calls: list[dict] = []

    def classify(self, batch, correction=None, previous_raw=None):
        self.calls.append({"ids": [c.id for c in batch], "correction": correction})
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        if callable(r):
            r = r(batch)
        return ProviderResponse(raw=r if isinstance(r, str) else json.dumps(r), latency_ms=1)

    def health(self):
        return True, "ok"


@pytest.fixture
def scripted():
    return ScriptedProvider


__all__ = ["valid_item", "ScriptedProvider", "ProviderUnavailable"]
