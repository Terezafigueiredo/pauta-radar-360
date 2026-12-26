# Arquitetura

Um único processo FastAPI serve a API e o painel estático. O banco é um arquivo SQLite. A IA fica atrás de uma interface de provedores e roda no próprio computador.

```mermaid
flowchart LR
  A[Comentários fictícios] --> B[Limpeza e proteção<br/>regras]
  B --> C[Classificação<br/>Qwen3:8B via Ollama]
  C --> D[Validação Pydantic]
  D --> E[Agregação, cobertura<br/>e score: código]
  E --> F[Recomendação<br/>Qwen3:8B via Ollama]
  F --> G[Validação Pydantic]
  G --> H[Decisão humana]
  D & G & H --> I[(SQLite: auditoria)]
```

## Quem faz o quê

| Etapa | Responsável | Motivo |
|---|---|---|
| Mascarar dados pessoais e sinalizar injeção | Regras (`re`) | Previsível, testável e anterior à IA |
| Classificar tema, intenção, sentimento, relevância, ironia e manipulação | IA local | Exige entender linguagem informal |
| Agregar, medir crescimento e cobertura, calcular o score | Python e SQL | Auditável e reproduzível |
| Redigir a recomendação | IA local | Linguagem; recebe só dados agregados e evidências já tratadas |
| Aprovar ou rejeitar | Pessoa | Nada é publicado automaticamente |

## Tecnologias

| Camada | Tecnologia |
|---|---|
| API | Python 3.12, FastAPI, Uvicorn |
| Validação e configuração | Pydantic, pydantic-settings |
| Banco | SQLite, pelo módulo `sqlite3` da biblioteca padrão |
| IA | Ollama com `qwen3:8b` (Q4_K_M), acessado por HTTPX |
| Painel | HTML, CSS e JavaScript puros, com gráficos em SVG e sem bibliotecas externas |
| Testes e ambiente | pytest, uv |

## Módulos

| Caminho | Função |
|---|---|
| `app/main.py` | Rotas da API e entrega do painel; recusa acesso que não seja local |
| `app/db.py` | Esquema SQLite e gatilhos que protegem as decisões |
| `app/schemas.py` | Contratos de entrada e saída da IA |
| `app/ai/guard.py` | Mascaramento, detecção de injeção e neutralização de delimitadores |
| `app/ai/ollama.py`, `simulated.py` | Provedor real e provedor por regras |
| `app/ai/prompts.py` | Prompts versionados |
| `app/radar/` | Limpeza e classificação em lotes |
| `app/gap/` | Agregação, cobertura, score, motor e recomendação |
| `app/approval.py`, `audit.py` | Decisão humana e registro das execuções |
| `app/briefing.py`, `legacy.py`, `export.py` | Briefing em Markdown, trilhas de continuidade e exportação |

## Banco de dados

| Tabela | Conteúdo |
|---|---|
| `matches`, `comments`, `catalog_items` | Partida, comentários já tratados e catálogo, todos com `is_synthetic` |
| `pipeline_runs`, `ai_runs` | Execuções e uma linha por chamada à IA: entrada, saída bruta, validação, latência e versão do prompt |
| `classifications` | Resultado validado por comentário |
| `opportunities` | Fatores, cobertura, evidências, recomendação e status |
| `decisions` | Histórico imutável de decisões |

**Rastreabilidade:** oportunidade → execução → chamada de IA → evidências → comentários.

Gatilhos do SQLite garantem as regras mesmo fora da API: toda oportunidade nasce pendente, o status só muda com uma decisão registrada e o histórico não pode ser alterado nem apagado.

## Uso da IA

- **Configuração:** `temperature=0`, `seed=42`, `num_ctx=8192`, `think=false` e saída restrita por JSON Schema.
- **Economia:** textos idênticos vão uma única vez ao modelo; repetições do mesmo autor não são enviadas.
- **Resposta inválida:** há uma nova tentativa com a mensagem de correção; depois, a resposta é rejeitada e registrada.
- **IA fora do ar:** a API responde 503. O provedor por regras só roda por escolha explícita e aparece rotulado como SIMULADO.

## Opportunity Gap Score

```
score = 0,25 × demanda + 0,25 × crescimento + 0,20 × intenção + 0,30 × (100 − cobertura)
```

| Fator (0 a 100) | Cálculo |
|---|---|
| Demanda | Autores distintos do tema ÷ maior número de autores entre os temas |
| Crescimento | Últimos 20 minutos comparados aos 20 anteriores, com suavização |
| Intenção | Parcela de dúvidas, pedidos de conteúdo e interesse comercial |
| Cobertura | Itens do catálogo fictício sobre o tema; 5 itens dedicados equivalem a 100 |

Para entrar no ranking, o tema precisa de pelo menos 3 evidências distintas e 3 autores distintos. Os pesos são hipóteses de produto, não calibradas com dados reais.

## Defesas contra prompt injection

1. Os comentários entram no prompt como JSON, em um bloco delimitado e descrito como dado não confiável.
2. Regras sinalizam padrões conhecidos, e o modelo também avalia se há manipulação.
3. Qualquer um dos dois sinais tira o comentário das evidências e do score.
4. A saída só é aceita dentro do esquema, com identificadores que existam no lote.
5. O modelo não recebe ferramentas, e sua resposta nunca é executada.

Essas camadas reduzem o risco, mas não garantem proteção contra ataques novos ou ofuscados.

## Rotas principais

| Método | Rota | Função |
|---|---|---|
| GET | `/api/health` | Estado da API e do provedor de IA |
| GET | `/api/events/{id}/comments`, `/indicators`, `/trends` | Comentários, indicadores e séries até um minuto |
| POST | `/api/gap/run` | Calcula as oportunidades |
| GET | `/api/opportunities`, `/{id}`, `/{id}/evidence` | Ranking, detalhe e evidências |
| POST | `/api/opportunities/{id}/recommendation` | Gera a recomendação com a IA |
| POST | `/api/opportunities/{id}/decision` | Registra a decisão humana |
| GET | `/api/opportunities/{id}/briefing.md` | Baixa o briefing |
| POST | `/api/radar/analisar` | Laboratório: classifica um texto digitado |
| GET | `/api/legado`, `/api/audit/runs` | Trilhas de continuidade e auditoria |

Com o servidor aberto, a documentação interativa fica em `http://127.0.0.1:8000/docs`. O Ollama atende em `http://127.0.0.1:11434`.
