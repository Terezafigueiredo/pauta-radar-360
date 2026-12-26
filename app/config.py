"""Configuração via variáveis de ambiente / .env (nunca versionado)."""
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", env_prefix="RADAR_", extra="ignore")

    db_path: Path = ROOT / "data" / "radar.db"
    demo_db_path: Path = ROOT / "data" / "demo" / "radar_demo.db"   # banco FICTÍCIO pronto; é copiado, nunca alterado
    ollama_url: str = "http://127.0.0.1:11434"   # somente loopback
    ollama_model: str = "qwen3:8b"
    ollama_timeout_s: float = 120.0
    ollama_num_ctx: int = 8192
    batch_size: int = 10
    seed: int = 42
    # Sal para pseudonimizar autores. Em produção viria de um cofre de segredos.
    author_salt: str = "salt-de-demonstracao-dados-ficticios"


settings = Settings()
