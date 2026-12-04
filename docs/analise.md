# Análise dos resultados

## 1. Resultados

Amostra: `./run.sh pipeline --input data/amostra --output pipeline_summary.json`.
Escala: o mesmo pipeline sobre `gerar_dados.py --modo escala --seed 42`
(5 milhões de eventos), em **2 min 13 s** num container local com 2 núcleos.

| Métrica (`pipeline_summary.json`) | Amostra (60 eventos) | Escala (5 000 000 eventos) |
|---|---|---|
| `event_counts` | view 40, add_to_cart 14, purchase 6 | view 3 002 011, add_to_cart 1 497 651, purchase 500 338 |
| `products_por_categoria` | eletronicos 4, livros 3, moda 3 | casa 50 240, eletronicos 50 217, esporte 49 497, livros 49 879, moda 50 167 |
| `usuarios_com_receita` | 6 | 50 |
| `categorias_ranqueadas` | livros, eletronicos, moda | casa, eletronicos, moda, livros, esporte |
| `top_category` | livros (R$ 885,52; 48,76%) | casa (R$ 25 766 547,13; 20,20%) |
| `ml_accuracy` | 0,9444 | 0,8112 |
| `sentiment_counts` | neg 10, neu 3, pos 2 | neg 416 584, neu 416 760, pos 416 656 |

Observações:

- Na amostra a proporção de compras (10,0%) já é a mesma da escala (10,0%),
  mas o ranking de categorias **não** é: com 6 compras, uma única compra de
  livro (R$ 520,12) decide o primeiro lugar. Conclusões de negócio só devem
  sair da escala.
- Na escala a receita é quase uniforme entre categorias (19,66% a 20,20%); o
  ranking do estágio `dw` existe, mas a diferença entre 1º e 5º é de 2,7%.
- O job da nuvem (silver/gold) reproduz a receita por categoria do estágio
  `sql` centavo a centavo nos 5 milhões de eventos.

## 2. Avaliação crítica do modelo (`ml`)

### Linha de base

**Escolhi como linha de base o classificador da classe majoritária** ("nunca
converte", `DummyClassifier(strategy="most_frequent")`), avaliado no mesmo
conjunto de teste. Motivo: a classe é desbalanceada (10% de conversão), e a
acurácia de um modelo só significa algo comparada ao que se obtém sem modelo
nenhum.

| | Amostra (teste: 18 eventos) | Escala (teste: 1 500 000 eventos) |
|---|---:|---:|
| Taxa de positivos no teste | 11,1% | 10,0% |
| **Linha de base** (sempre 0) | **0,8889** | **0,9000** |
| Árvore de decisão (exigida) | 0,9444 | **0,8112** |
| Precisão / revocação da classe 1 | 1,00 / 0,50 | 0,099 / 0,110 |
| Profundidade / folhas da árvore | 4 / 7 | 143 / 644 969 |

### Leitura

- **Na amostra**, a árvore "ganha" da linha de base por **um** evento
  (17 acertos de 18 contra 16). Com 18 exemplos de teste, um acerto vale 5,6
  pontos de acurácia: a diferença é ruído, não sinal.
- **Na escala, o modelo é pior do que não ter modelo**: 0,8112 contra 0,9000.
  A precisão na classe "converteu" (9,9%) é igual à taxa base de conversão
  (10,0%), ou seja, quando a árvore prevê compra ela acerta tanto quanto um
  sorteio.
- **Por quê:** as features permitidas não carregam informação sobre conversão.
  No gerador, `event_type` é sorteado com pesos fixos (6:3:1),
  **independentemente** do preço, do `price_ratio` e do usuário. Sem sinal, a
  árvore sem limite de profundidade decora ruído: 644 969 folhas para 3,5
  milhões de exemplos de treino (*overfitting* clássico), e cada folha prevê a
  classe que caiu ali por acaso.
- Testei uma árvore com `max_depth=5` e `class_weight="balanced"`: revocação
  0,88, mas precisão 0,10 e acurácia 0,197. Ajustar o modelo não resolve:
  falta sinal nas features.

### Por que `event_type_idx` não pode ser feature

`event_type_idx` é o próprio rótulo codificado de outra forma: o gerador define
`converteu = 1` **se e somente se** `event_type == "purchase"`, que é
`event_type_idx == 2`. Medido nos 5 milhões de linhas: todos os 500 338 eventos
com `event_type_idx = 2` têm `converteu = 1`, e nenhum evento com índice 0 ou 1
tem. Usá-la daria acurácia 1,0 por **vazamento de alvo** (*target leakage*):
o modelo "preveria" a compra lendo o registro da compra. Em produção ela nem
existiria no momento da previsão, porque o tipo do evento só é conhecido depois
que o cliente compra (ou não).

### O que eu faria para ter um modelo útil

1. Mudar o grão: prever conversão por **sessão** ou por par usuário-produto, não
   por evento isolado.
2. Features de comportamento conhecidas antes da compra: nº de visualizações do
   produto pelo usuário, tempo desde a última visualização, carrinho aberto,
   preço relativo à média da categoria.
3. Métricas adequadas ao desbalanceamento: AUC-PR, precisão@k, revocação,
   sempre contra a linha de base.
4. Validação temporal (treinar no passado, testar no futuro) em vez de
   `shuffle=True`, que mistura eventos de anos diferentes.

## 3. Sentimento calculado × `rating`

| Sentimento | Amostra: ratings | Escala: ratings | Rating médio (escala) |
|---|---|---|---:|
| `neg` | 1 (5), 2 (5) | 1 (207 701), 2 (208 883) | 1,50 |
| `neu` | 3 (3) | 3 (416 760) | 3,00 |
| `pos` | 4 (2) | 4 (208 363), 5 (208 293) | 4,50 |

A concordância é **total**: todo `neg` tem nota 1–2, todo `neu` tem nota 3 e
todo `pos` tem nota 4–5, na amostra e nas 1,25 milhão de reviews da escala.

Isso não prova que o léxico é bom. O gerador sorteia o texto entre **9 frases
fixas** e escolhe o `rating` de acordo com o rótulo de cada frase; o léxico do
enunciado foi feito para essas frases. A relação perfeita é uma propriedade do
dado sintético.

## 4. Limitações da abordagem de sentimento e melhorias

| Limitação | Exemplo concreto nos dados | Melhoria |
|---|---|---|
| **Negação** tratada por acaso | "pessimo quebrou rapido **nao recomendo**": `recomendo` conta como positivo; só dá `neg` porque há 3 negativos (`pessimo`, `quebrou`, `nao`) contra 1 positivo | janela de negação: inverter a polaridade do token seguinte a `nao`/`nunca` |
| **Intensificadores** contam como positivo | `muito`, `bastante` e `super` estão no léxico positivo: "muito ruim" vira empate (`neu`) | tratar intensificadores como multiplicadores do token vizinho |
| **Correspondência exata** de token | `rapido` não casa com `rapida`; `ótima` (com acento) não casa com `otima`; `Excelente` (maiúscula) não casa | normalizar (minúsculas, remover acentos) e reduzir à raiz (*stemming*) antes da comparação |
| **Vocabulário fechado** | 3 das 9 frases não têm nenhum token do léxico (todas `neu` por empate 0 × 0); qualquer palavra fora da lista é ignorada | léxico maior para PT-BR ou modelo supervisionado treinado com o próprio `rating` como rótulo |
| **Ironia e contexto** | "ótimo, quebrou no primeiro dia" seria `pos` | modelo contextual (embeddings / transformer em português) |
| **Empate vira neutro** | 1 positivo × 1 negativo = `neu`, mesmo com nota 1 | pesos por termo e limiar calibrado contra o `rating` |

Como o `rating` existe para todas as reviews, o próximo passo natural seria
usá-lo como rótulo e avaliar o léxico (ou treinar um classificador) com
precisão e revocação por classe, em vez de assumir que o léxico está certo.
