# Amostra de avaliação (40 comentários FICTÍCIOS)

**Status dos rótulos: RASCUNHO — aguardando revisão humana.**
Resultados calculados antes da revisão são **preliminares** e marcados como tal.

- Escrita à mão, **separada** dos exemplos few-shot do prompt (`app/ai/prompts.py`) e dos modelos de frase do gerador sintético.
- Rótulos definidos **antes** de rodar o modelo. O modelo nunca é usado como fonte de verdade.
- Campos avaliados: `tema`, `intencao`, `relevante`, `ironia`, `suspeita_manipulacao`.
- `ambiguo=1` marca itens em que mais de um rótulo é defensável. As métricas são reportadas com e sem esses itens.
- `e35` já está com o telefone mascarado (simula a saída do guard).

Como revisar: altere as colunas de rótulo diretamente no CSV e registre a revisão no commit.
