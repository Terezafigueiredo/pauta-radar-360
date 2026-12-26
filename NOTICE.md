# Escopo da licença e atribuições · License scope and attributions

## O que a licença MIT cobre · What the MIT license covers
Código, testes, scripts, interface, documentação e dados sintéticos: `app/`, `static/`, `scripts/`, `tests/`, `docs/`, `data/`, `evidence/` e os arquivos de configuração da raiz.

*Code, tests, scripts, interface, documentation and synthetic data: the folders above and the root configuration files.*

## O que a licença MIT não cobre · What it does not cover
Todos os direitos reservados a Tereza Figueiredo, sem permissão de reutilização · *All rights reserved, no reuse permitted*:

- a ilustração da fada, o nome e a assinatura visual **Fairy Tech**;
- os vídeos do projeto e suas trilhas;
- o conteúdo da pasta `media/`, incluindo a capa.

O nome e o logotipo do projeto também não são licenciados. *The project name and logo are not licensed either.*

## Componentes de terceiros · Third-party components
Não são distribuídos neste repositório; são baixados na instalação, cada um com sua licença. *Not distributed here; downloaded at install time under their own licenses.*

| Componente | Licença |
|---|---|
| FastAPI, Pydantic, pydantic-settings, pytest | MIT |
| Uvicorn, HTTPX, Starlette | BSD-3-Clause |
| Ollama | MIT |
| Modelo Qwen3:8B | Apache-2.0 |

As dependências indiretas estão em `uv.lock`; entre elas, `certifi` usa MPL-2.0 e `opentelemetry-api`, Apache-2.0.
