"""Provedor local via Ollama (somente loopback 127.0.0.1)."""
from __future__ import annotations

import time
from urllib.parse import urlparse

import httpx

from app.ai.base import ProviderResponse, ProviderUnavailable
from app.ai.prompts import CLASSIFY_SYSTEM, RECOMMEND_SYSTEM, build_classify_user, build_recommend_user
from app.config import settings
from app.schemas import CommentForAI, json_schema_for_llm, recommendation_json_schema

_LOOPBACK = {"127.0.0.1", "localhost", "::1"}


class OllamaProvider:
    name = "ollama"
    mode = "real"

    def __init__(self, url: str | None = None, model: str | None = None,
                 client: httpx.Client | None = None) -> None:
        self.url = (url or settings.ollama_url).rstrip("/")
        host = urlparse(self.url).hostname
        if host not in _LOOPBACK:
            raise ValueError(f"Ollama deve ser acessado só por loopback, recebido: {host}")
        self.model = model or settings.ollama_model
        self._client = client or httpx.Client(timeout=settings.ollama_timeout_s)

    def _chat(self, messages: list[dict], schema: dict) -> ProviderResponse:
        body = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "think": False,                       # sem raciocínio longo: mais rápido e previsível
            "format": schema,                     # structured outputs (restringe a geração)
            "options": {"temperature": 0, "seed": settings.seed, "num_ctx": settings.ollama_num_ctx},
        }
        t0 = time.perf_counter()
        try:
            r = self._client.post(f"{self.url}/api/chat", json=body)
        except (httpx.ConnectError, httpx.TimeoutException) as exc:
            raise ProviderUnavailable(f"Ollama indisponível ({type(exc).__name__})") from exc
        latency = int((time.perf_counter() - t0) * 1000)
        if r.status_code == 404:
            raise ProviderUnavailable(f"modelo '{self.model}' não encontrado no Ollama")
        if r.status_code >= 400:
            raise ProviderUnavailable(f"Ollama respondeu HTTP {r.status_code}")
        data = r.json()
        return ProviderResponse(
            raw=data.get("message", {}).get("content", ""),
            latency_ms=latency,
            meta={k: data.get(k) for k in ("prompt_eval_count", "eval_count", "total_duration", "load_duration")},
        )

    def classify(self, batch: list[CommentForAI], correction: str | None = None,
                 previous_raw: str | None = None) -> ProviderResponse:
        messages = [
            {"role": "system", "content": CLASSIFY_SYSTEM},
            {"role": "user", "content": build_classify_user(batch)},
        ]
        if correction:
            messages += [{"role": "assistant", "content": previous_raw or ""},
                         {"role": "user", "content": correction}]
        return self._chat(messages, json_schema_for_llm())

    def recommend(self, context: dict, correction: str | None = None,
                  previous_raw: str | None = None) -> ProviderResponse:
        messages = [
            {"role": "system", "content": RECOMMEND_SYSTEM},
            {"role": "user", "content": build_recommend_user(context)},
        ]
        if correction:
            messages += [{"role": "assistant", "content": previous_raw or ""},
                         {"role": "user", "content": correction}]
        return self._chat(messages, recommendation_json_schema())

    def warmup(self, timeout_s: float = 300.0) -> float:
        """Carrega o modelo na GPU (partida a frio). Devolve o tempo em segundos."""
        t0 = time.perf_counter()
        try:
            self._client.post(f"{self.url}/api/generate",
                              json={"model": self.model, "prompt": "ok", "stream": False, "think": False,
                                    "options": {"num_predict": 1, "num_ctx": settings.ollama_num_ctx}},
                              timeout=timeout_s).raise_for_status()
        except (httpx.HTTPError) as exc:
            raise ProviderUnavailable(f"falha ao carregar o modelo ({type(exc).__name__})") from exc
        return time.perf_counter() - t0

    def health(self) -> tuple[bool, str]:
        try:
            r = self._client.get(f"{self.url}/api/tags", timeout=5)
            names = [m["name"] for m in r.json().get("models", [])]
        except Exception as exc:  # noqa: BLE001
            return False, f"Ollama indisponível: {type(exc).__name__}"
        if self.model not in names:
            return False, f"modelo {self.model} não instalado"
        return True, "ok"
