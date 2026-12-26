"""Sobe a API local. Escuta SOMENTE em 127.0.0.1 (não exposta na rede)."""
import shutil
import sys
from pathlib import Path

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import settings  # noqa: E402


def prepare_db() -> None:
    """Sem banco local, usa uma cópia do banco fictício de demonstração (o original nunca é alterado)."""
    if settings.db_path.exists() or not settings.demo_db_path.exists():
        return
    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(settings.demo_db_path, settings.db_path)
    print("Banco de demonstração (DADOS FICTÍCIOS) copiado para uso local.")


if __name__ == "__main__":
    prepare_db()
    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, reload=False)
