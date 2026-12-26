"""Interface comum dos provedores de IA."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from app.schemas import CommentForAI, Mode


class ProviderUnavailable(RuntimeError):
    """Provedor fora do ar, modelo ausente ou tempo esgotado."""


@dataclass
class ProviderResponse:
    raw: str                      # texto bruto devolvido pelo modelo (nunca executado)
    latency_ms: int
    meta: dict = field(default_factory=dict)  # tokens, etc.


class LLMProvider(Protocol):
    name: str
    model: str
    mode: Mode

    def classify(self, batch: list[CommentForAI], correction: str | None = None,
                 previous_raw: str | None = None) -> ProviderResponse: ...

    def recommend(self, context: dict, correction: str | None = None,
                  previous_raw: str | None = None) -> ProviderResponse: ...

    def health(self) -> tuple[bool, str]: ...


def get_provider(name: str) -> LLMProvider:
    """Escolha explícita. Não existe fallback automático para o modo simulado."""
    if name == "ollama":
        from app.ai.ollama import OllamaProvider
        return OllamaProvider()
    if name == "simulated":
        from app.ai.simulated import SimulatedProvider
        return SimulatedProvider()
    raise ValueError(f"provedor desconhecido: {name!r} (use 'ollama' ou 'simulated')")
