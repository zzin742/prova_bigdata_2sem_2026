# Modelo dimensional da MercadoFacil

DDL completo e consulta analítica: [`modelo-dimensional.sql`](modelo-dimensional.sql).

## Processo de negócio e grão

O processo modelado é a **jornada de compra no marketplace**: visualizar,
colocar no carrinho, comprar. As perguntas que o modelo precisa responder são
de receita, conversão do funil e ticket médio, recortadas por produto,
categoria, marca, período e segmento de cliente.

**Grão da fato principal (`fato_eventos`): um evento por `event_id`.**

- É o grão **mais fino** que a origem oferece (cada linha de `events.jsonl`).
  Com ele dá para responder conversão (contar `view` e `purchase` na mesma
  tabela) e receita (somar `purchase`). Um grão agregado (ex.: receita por
  produto e dia) perderia o funil e o recorte por hora.
- O custo é volume: 5 milhões de linhas no dataset em escala. É aceitável
  porque a fato é estreita (5 chaves inteiras + 4 medidas) e, no lake, vira
  Parquet particionado.
- Alternativa considerada: uma fato só de **compras** (grão: item comprado).
  Menor (10% das linhas), mas não responde conversão, que é a pergunta central
  do funil (`docs/visualizacao.md`, gráfico 2).

Uma segunda fato, **`fato_avaliacoes`** (grão: uma review), compartilha a
dimensão de produto (dimensão conformada). Reviews não têm usuário nem data na
origem, por isso não se ligam a `dim_usuario` nem a `dim_data`.

## Esquema estrela

```
                 dim_data (data_sk)
                        |
 dim_usuario ---- fato_eventos ---- dim_produto ---- fato_avaliacoes
 (usuario_sk)      (event_id)       (produto_sk)       (review_id)
                        |
               dim_tipo_evento (tipo_evento_sk)
```

## Tabelas, chaves e justificativas

| Tabela | Chaves | Atributos | Justificativa |
|---|---|---|---|
| `dim_data` | `data_sk` = `yyyymmdd` (inteiro) | data, ano, trimestre, mês, `ano_mes`, dia, dia da semana, fim de semana | `ts` vai de 2024-01-01 a 2033-07-04 (3 473 dias): a dimensão é pequena e evita recalcular calendário em cada consulta. Chave inteira legível facilita particionar a fato por data |
| `dim_produto` | `produto_sk` (substituta); `product_id` (natural) | categoria, marca, título, preço de catálogo, `valido_de`, `valido_ate`, `versao_atual` | **SCD tipo 2**: se um produto muda de categoria ou de preço, a receita passada continua atribuída à categoria da época. Por isso a chave substituta, e não o `product_id`, liga a fato |
| `dim_usuario` | `usuario_sk`; `user_hash` (HMAC do `user_id`) | `user_bucket` | só 50 usuários no dataset; guardo o hash em vez do `user_id` (minimização da LGPD, ver `fundamentos.md`). `user_bucket` permite análise por segmento |
| `dim_tipo_evento` | `tipo_evento_sk` | `event_type`, `etapa_funil` (1 a 3), `gera_receita` | 3 linhas, mas guarda a **ordem do funil** e a regra de negócio "só `purchase` gera receita" num único lugar |
| `fato_eventos` | PK `event_id` (dimensão degenerada); FKs para as 4 dimensões | `ts`, `hora_do_dia` | `event_id` fica na fato porque não tem atributos próprios, mas é a chave de deduplicação da silver |
| `fato_avaliacoes` | PK `review_id`; FK `produto_sk` | — | liga sentimento e nota ao catálogo |

## Medidas

| Medida | Tabela | Tipo | Observação |
|---|---|---|---|
| `qtd_eventos` (=1) | fato_eventos | aditiva | conta eventos em qualquer recorte; conversão = soma de `purchase` / soma de `view` |
| `valor_receita` | fato_eventos | aditiva | `preco_evento` se `purchase`, senão 0. Somar é seguro em qualquer dimensão; reproduz a regra do estágio `sql` |
| `preco_evento` | fato_eventos | não aditiva entre tipos | somar preço de `view` não tem significado; usar só com filtro de tipo ou em média |
| `variacao_preco` | fato_eventos | aditiva | `preco_evento − preco_catalogo`; mede desconto/ágio (no dataset, ±10%) |
| `rating` | fato_avaliacoes | semiaditiva (média) | analisa-se em média, não em soma |
| `qtd_tokens`, `sentimento` | fato_avaliacoes | aditiva / atributo | saída do estágio `nlp` |

Dinheiro em `DECIMAL(12,2)`: soma exata, sem erro de ponto flutuante.

## Consulta analítica

**Pergunta de negócio:** *em 2025, por categoria e trimestre, quanto do funil
vira compra, qual o ticket médio e qual categoria converte melhor em cada
trimestre?*

A consulta está no final de `modelo-dimensional.sql`. Validei o DDL e a consulta
carregando o dataset em escala (5 mi de eventos) num SQLite: a receita total da
fato (R$ 127.579.287,65) é igual à soma da saída do estágio `sql`. Trecho do
resultado (4 s):

| category | trimestre | visualizações | compras | % conversão | receita | ticket médio | rank |
|---|---:|---:|---:|---:|---:|---:|---:|
| eletronicos | 1 | 15 609 | 2 679 | 17,16 | 679 130,24 | 253,50 | 1 |
| livros | 2 | 15 628 | 2 699 | 17,27 | 690 138,53 | 255,70 | 1 |
| esporte | 3 | 15 463 | 2 695 | 17,43 | 669 736,02 | 248,51 | 1 |
| eletronicos | 4 | 15 859 | 2 693 | 16,98 | 694 011,69 | 257,71 | 1 |

Leitura: a categoria líder em conversão muda a cada trimestre e a diferença
entre a 1ª e a 5ª fica em ~1 ponto percentual (16,15% a 17,43%). Nos dados
sintéticos não há categoria estruturalmente melhor; numa base real, essa mesma
consulta mostraria sazonalidade por categoria.

## Relação com o pipeline

- O estágio `dw` é a **camada de consumo** deste modelo: ranqueia a receita
  por categoria com `ROW_NUMBER() OVER (ORDER BY revenue DESC, category ASC)`,
  que é a mesma consulta de top-N que rodaria sobre `fato_eventos ⋈ dim_produto`.
- Na nuvem, a gold `receita_por_categoria` e `vendas_mensais` são agregados
  desta fato (por categoria e por `ano_mes`).
