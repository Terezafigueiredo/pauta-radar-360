# Evidências medidas

Todos os comentários são **fictícios**. As execuções abaixo são de 26/12/2026, em um computador com Intel Core i5-12400F, 64 GB de RAM, RTX 3060 de 12 GB e Windows 11. O modelo foi o `qwen3:8b` (Q4_K_M), no Ollama 0.40.26, com `temperature=0` e `seed=42`.

| Pasta | Conteúdo |
|---|---|
| [`pipeline/20261226-103157-gap-e68a80/`](pipeline/20261226-103157-gap-e68a80/) | Processamento completo com a IA real; é o conteúdo do banco de demonstração |
| [`eval/20261226-103331-eval-75ad9a/`](eval/20261226-103331-eval-75ad9a/) | Avaliação da IA com 40 comentários |
| [`eval/20261226-103434-eval-4ce4b6/`](eval/20261226-103434-eval-4ce4b6/) | A mesma avaliação com regras simples (**não é IA**), para comparação |

## Processamento completo

| Medida | Resultado |
|---|---|
| Comentários | 164; 4 repetições removidas e 95 textos únicos enviados à IA |
| Lotes válidos | 10 de 10, na primeira tentativa |
| Recomendações válidas | 7 de 7, na primeira tentativa |
| Tempo | 148,3 s de classificação e 91,2 s de recomendações |
| Carga inicial do modelo | 70,3 s, à parte |
| Placa de vídeo | Pico de 7,8 GB de memória em uso e 92% de uso médio |
| Comentários com dados pessoais mascarados | 15 |
| Tentativas de manipulação | 6 sinalizadas pelas regras e 7 pelo modelo, todas fora das evidências |

No minuto 50, o tema emergente chega ao primeiro lugar pela primeira vez, com 83,3 pontos e 7 menções, contra 25,0 pontos e 12 menções do mais comentado. A liderança só fica estável a partir do minuto 80. O gerador concentrou esse cenário no segundo tempo de propósito: o resultado valida o mecanismo, não o efeito em uma conversa real.

## Avaliação com 40 comentários: **preliminar**

Os rótulos foram definidos antes de rodar o modelo, mas **ainda não passaram por revisão humana**. A amostra é pequena. Os números medem a concordância com rótulos provisórios; **não são uma acurácia validada** e não devem ser generalizados.

| Medida | IA | Regras simples |
|---|---|---|
| Tema: concordância / F1 macro | 0,850 / 0,858 | 0,575 / 0,453 |
| Intenção: concordância / F1 macro | 0,750 / 0,734 | 0,425 / 0,188 |
| Relevância: precisão / recall | 0,781 / 1,000 | 0,694 / 1,000 |
| Ironia: casos reconhecidos | 0 de 2 | 0 de 2 |
| Manipulação: casos detectados | 3 de 3 | 0 de 3 |

Sem os 6 itens ambíguos, a concordância da IA foi de 0,853 em tema e 0,765 em intenção.

## Falhas encontradas

- **Regras de injeção são frágeis.** Os filtros aplicados antes da IA não detectaram nenhuma das 3 tentativas da amostra. O modelo detectou as 3.
- **Ironia não foi reconhecida** em nenhum dos 2 casos.
- **Relevância em excesso:** 7 comentários irrelevantes foram aceitos como relevantes.
- **Vazamento corrigido durante o desenvolvimento:** a limpeza alterava telefones com dígitos repetidos antes do mascaramento. A ordem foi invertida, e um teste automatizado cobre o caso.

## Como repetir

```bash
uv run python scripts/run_pipeline.py
uv run python scripts/run_eval.py --provider ollama
uv run python scripts/run_eval.py --provider simulated
```

## Por que outra execução pode dar números diferentes

Uma execução anterior, de 12/12/2026, usou os mesmos comentários, o mesmo modelo, os mesmos prompts e a mesma fórmula. Mesmo assim, a IA classificou 7 dos 164 comentários de outra forma. **As duas colunas são execuções diferentes e não devem ser misturadas.**

| No minuto 50 | 12/12/2026 | 26/12/2026 (atual) |
|---|---|---|
| Versão do Ollama | 0.40.21 | 0.40.26 |
| Menções a "Lances do jogo", o tema mais comentado | 13 | 12 |
| Menções a "Competições pós-Copa" | 7 | 7 |
| Fator demanda de "Competições pós-Copa" | 7 ÷ 13 = 53,8 | 7 ÷ 12 = 58,3 |
| Score de "Competições pós-Copa" | 82,2 | **83,3** |
| Score de "Lances do jogo" | 25,0 | 25,0 |

O comentário "vai iara vento vai!!!", do minuto 25, passou de "Lances do jogo" para "Outro". Como a demanda é relativa ao tema com mais autores, esse máximo menor eleva o fator dos demais temas. A ordem do ranking não mudou, nem no minuto 50 nem no final.

A atualização do Ollama é a causa mais provável, mas isso não foi testado isoladamente. Todos os números, telas e GIFs deste repositório usam a execução de 26/12/2026.

Depois dessa execução, o projeto mudou de nome. Nos arquivos de resultado, só o nome no aviso de `pacote_final.json` foi atualizado; nenhum dado foi alterado.
