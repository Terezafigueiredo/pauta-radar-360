"""Utilitários dos scripts: monitor de GPU, identificação do modelo e escrita de evidências.

Evidências nunca contêm caminhos pessoais, nome de usuário ou e-mail.
"""
from __future__ import annotations

import json
import platform
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")  # console do Windows

from app.config import settings  # noqa: E402


class GpuMonitor:
    """Amostra nvidia-smi a cada `interval` s durante a execução."""

    def __init__(self, interval: float = 1.0) -> None:
        self.interval = interval
        self.samples: list[tuple[int, int]] = []
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._loop, daemon=True)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                out = subprocess.run(
                    ["nvidia-smi", "--query-gpu=memory.used,utilization.gpu", "--format=csv,noheader,nounits"],
                    capture_output=True, text=True, timeout=5, check=True).stdout.strip()
                used, util = (int(x) for x in out.split(","))
                self.samples.append((used, util))
            except Exception:  # noqa: BLE001
                pass
            self._stop.wait(self.interval)

    def __enter__(self):
        self._t.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self._t.join(timeout=5)

    def report(self) -> dict:
        if not self.samples:
            return {"disponivel": False}
        vram = [s[0] for s in self.samples]
        util = [s[1] for s in self.samples]
        return {"disponivel": True, "amostras": len(self.samples), "vram_max_mb": max(vram),
                "uso_gpu_medio_pct": round(statistics.mean(util), 1), "uso_gpu_max_pct": max(util)}


def model_info() -> dict:
    try:
        r = httpx.post(f"{settings.ollama_url}/api/show", json={"model": settings.ollama_model}, timeout=10)
        d = r.json().get("details", {})
        v = httpx.get(f"{settings.ollama_url}/api/version", timeout=5).json().get("version")
        return {"modelo": settings.ollama_model, "familia": d.get("family"), "parametros": d.get("parameter_size"),
                "quantizacao": d.get("quantization_level"), "formato": d.get("format"), "ollama_versao": v,
                "num_ctx": settings.ollama_num_ctx, "temperature": 0, "seed": settings.seed, "think": False,
                "structured_output": "JSON Schema (Pydantic) via parâmetro format"}
    except Exception as exc:  # noqa: BLE001
        return {"modelo": settings.ollama_model, "erro": type(exc).__name__}


def environment() -> dict:
    gpu = "indisponível"
    try:
        gpu = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,driver_version",
                              "--format=csv,noheader"], capture_output=True, text=True, timeout=5).stdout.strip()
    except Exception:  # noqa: BLE001
        pass
    return {"so": f"{platform.system()} {platform.release()}", "python": platform.python_version(),
            "cpu": platform.processor(), "gpu": gpu}


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def latency_stats(ms: list[int]) -> dict:
    if not ms:
        return {}
    s = sorted(ms)
    return {"n": len(s), "media_ms": round(statistics.mean(s)), "mediana_ms": round(statistics.median(s)),
            "p95_ms": s[min(len(s) - 1, int(0.95 * len(s)))], "max_ms": s[-1], "min_ms": s[0]}
