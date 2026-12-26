# Fórmulas do motor Opportunity Gap (gap-v1)

Score = 0,25×demanda + 0,25×crescimento + 0,20×intenção + 0,30×(100 − cobertura)  (pesos-hipótese: {'demanda': 0.25, 'crescimento': 0.25, 'intencao': 0.2, 'lacuna': 0.3})

| Fator | Cálculo (0–100) |
|---|---|
| Demanda | 100 × autores distintos do tema / maior nº de autores entre os temas analisados |
| Crescimento | janela recente (20 min) × anterior; suavizado = (recente − anterior) / (anterior + 2); fator = 100 × clip(suavizado / 1.0, 0, 1). Sem histórico (minuto < 40) ou recente < 2 → 0 |
| Intenção | 100 × menções acionáveis (dúvida, pedido de conteúdo, interesse comercial) / menções do tema |
| Cobertura | 100 × min(1, Σ pesos / 5); item com o tema principal = 1,0; secundário = 0,5 |

Menção elegível: não flood, sem sinal de injeção (regras ou modelo), intenção ≠ spam, relevante, tema ≠ outro.
Elegibilidade da oportunidade: ≥ 3 evidências distintas (texto e autor) e ≥ 3 autores distintos.
Cobertura medida apenas no catálogo FICTÍCIO: ausência aqui não prova ausência de conteúdo em um acervo real.
