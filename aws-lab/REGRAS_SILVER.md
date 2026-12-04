# Regras da camada silver

O job (`aws-lab/job/etl_mercadofacil.py`) lê o **raw** com todos os campos como
texto (`StringType`) e modo `PERMISSIVE`. Ler como texto primeiro permite
separar "campo ausente" de "tipo inválido" e guardar o valor original na
quarentena, em vez de o Spark transformar silenciosamente `"abc"` em `null`.

Cada registro recebe no máximo **um** motivo: o da primeira regra violada, na
ordem das tabelas abaixo. Registros com motivo vão para `quarentena/`; os demais
são tipados e gravados em Parquet + Snappy na `silver/`.

## Eventos (`raw/events/` → `silver/events/`, particionado por `event_type`)

| Ordem | Motivo na quarentena | Regra | Por que |
|---:|---|---|---|
| 1 | `json_malformado` | a linha não é um JSON válido (`_corrupt_record` preenchido) | não há campos confiáveis para validar |
| 2 | `campo_obrigatorio_nulo` | algum de `event_id`, `user_id`, `product_id`, `event_type`, `price`, `ts` nulo ou vazio | sem esses campos o evento não entra em nenhuma métrica (receita, funil, usuário) |
| 3 | `tipo_invalido` | `user_id`, `product_id` ou `ts` não são inteiros (`^-?\d+$`); `price` não converte para número | evita que um cast silencioso vire `null` e some da soma |
| 4 | `event_type_fora_do_dominio` | `event_type` fora de `{view, add_to_cart, purchase}` | o domínio é fechado no gerador; valor novo indica erro de origem ou evento não modelado |
| 5 | `preco_invalido` | `price ≤ 0`, `NaN` ou `> 100 000` | o preço de catálogo vai de 10 a 500 e o do evento varia ±10% (medido: 9,03 a 549,89 nos 5 mi de eventos); o teto pega erros de unidade (centavos como reais) sem rejeitar produtos caros legítimos |
| 6 | `ts_fora_da_faixa` | `ts` antes de 2000-01-01 ou a partir de 2100-01-01 | pega `ts` em milissegundos ou zerado; o dataset vai de 2024-01-01 a 2033-07-04 |
| 7 | `produto_inexistente` | `product_id` não existe na silver de produtos | integridade referencial: sem produto não há categoria, e a receita por categoria ficaria menor que a receita total |
| 8 | `event_id_duplicado` | segunda ocorrência em diante do mesmo `event_id` | `event_id` é a chave do evento; reenvio da origem não pode contar compra duas vezes |

**Duplicatas:** entre os registros válidos com o mesmo `event_id`, fica o de
menor `ts` (depois menor `price` e `user_id`, para o desempate ser
determinístico); os demais vão para a quarentena. A deduplicação roda **depois**
das regras 1 a 7, para que um registro inválido não "ganhe" de um válido.

**Tipagem na silver:** `user_id` e `product_id` → `bigint`; `price` →
`decimal(12,2)` (soma exata de dinheiro, sem erro de ponto flutuante); `ts` →
`bigint`; nova coluna `event_date` (`date`, UTC) derivada de `ts`.

## Produtos (`raw/products/` → `silver/products/`)

| Ordem | Motivo | Regra |
|---:|---|---|
| 1 | `json_malformado` | registro do array JSON ilegível |
| 2 | `campo_obrigatorio_nulo` | `product_id`, `category` ou `price` nulo/vazio |
| 3 | `tipo_invalido` | `product_id` não inteiro ou `price` não numérico |
| 4 | `preco_invalido` | `price ≤ 0`, `NaN` ou `> 100 000` |
| 5 | `product_id_duplicado` | segunda ocorrência do mesmo `product_id` (fica o de menor preço, depois menor título) |

Produtos são validados **antes** dos eventos e reviews, porque a regra
`produto_inexistente` usa a silver de produtos como referência.

## Reviews (`raw/reviews/` → `silver/reviews/`)

| Ordem | Motivo | Regra |
|---:|---|---|
| 1 | `json_malformado` | linha não é JSON válido |
| 2 | `campo_obrigatorio_nulo` | `review_id`, `product_id` ou `rating` nulo/vazio |
| 3 | `tipo_invalido` | `product_id` ou `rating` não inteiros |
| 4 | `rating_fora_da_faixa` | `rating` fora de 1 a 5 |
| 5 | `produto_inexistente` | `product_id` fora da silver de produtos |
| 6 | `review_id_duplicado` | segunda ocorrência do mesmo `review_id` |

## Quarentena (`quarentena/entidade=<events|products|reviews>/`)

Uma tabela Parquet para as três entidades, particionada por `entidade`, com:

| Coluna | Conteúdo |
|---|---|
| `registro_original` | os campos lidos, em JSON, **com os valores originais em texto** (ex.: `"user_id":"abc"`) |
| `linha_corrompida` | a linha bruta, quando o JSON era malformado |
| `motivo` | um dos motivos acima |
| `processado_em` | timestamp UTC da execução |

Tratamento: a quarentena **não** é descartada nem corrigida automaticamente. O
job registra a contagem por `entidade:motivo` nas métricas do log (CloudWatch),
o que permite alertar quando um motivo cresce. A correção é feita na origem e o
registro volta pelo raw na próxima carga; como o job reescreve silver e gold a
partir do raw, o reprocessamento é idempotente.

## Como as regras foram testadas

O gerador só produz dados limpos (nos 5 milhões de eventos a quarentena fica
vazia). Para provar cada regra, `aws-lab/scripts/injetar_sujeira.py` copia o raw
e acrescenta **um registro inválido conhecido por regra**. Resultado da execução
local com 20 000 eventos (`aws-lab/scripts/rodar_job_local.sh 20000`):

```
events_raw 20008 -> events_silver 20000     products_raw 1001 -> products_silver 1000
reviews_raw 5001 -> reviews_silver 5000
quarentena: events:json_malformado 1, events:campo_obrigatorio_nulo 1, events:tipo_invalido 1,
            events:event_type_fora_do_dominio 1, events:preco_invalido 1, events:ts_fora_da_faixa 1,
            events:produto_inexistente 1, events:event_id_duplicado 1,
            products:preco_invalido 1, reviews:rating_fora_da_faixa 1
```

Cada registro sujo caiu na quarentena com o motivo esperado, e nenhum registro
limpo foi rejeitado. O teste automatizado está em `tests/test_job_etl.py`.
