# Fundamentos de Big Data na MercadoFacil

Todos os números abaixo foram medidos sobre o dataset em escala gerado com
`python gerar_dados.py --modo escala --seed 42` (padrão: 5 milhões de eventos) e
sobre as execuções locais descritas em `docs/analise.md` e `aws-lab/nuvem.md`.

## 1. Por que é um problema de Big Data

Escolhi os **4 V's que os dados conseguem sustentar com números** (volume,
variedade, velocidade e veracidade) e o **valor** como critério de negócio.
Não incluí "variabilidade" ou "visualização" porque os dados sintéticos não
trazem nenhuma métrica que os distinga.

| Característica | Métrica escolhida | Valor medido | Por que essa métrica |
|---|---|---|---|
| **Volume** | bytes e linhas por base | 5 000 000 eventos (654 MB em JSONL), 1 250 000 reviews (150 MB), 250 000 produtos (35 MB); **984 MB** no total com os 7 arquivos | o custo de processar cresce com bytes lidos, não com nº de arquivos |
| | crescimento | o gerador escala linearmente: 130,8 bytes por evento em JSONL; o cenário de custo do enunciado (1 TB por base) equivale a ~8,4 bilhões de eventos | mostra que a carga sai de "cabe na memória" (amostra: 60 eventos, 7,7 KB) para "precisa de disco distribuído" |
| **Variedade** | formatos e grau de estrutura | 5 formatos: JSON Lines (eventos, reviews), array JSON (produtos), Parquet (eventos, produtos, features), texto livre (títulos, texto das reviews) | cada formato exige um leitor diferente; o texto das reviews é não estruturado e precisa de NLP |
| **Velocidade** | taxa de chegada e de processamento | a origem emite 1 evento por minuto por fluxo (`ts` de 2024-01-01 a 2033-07-04 nos 5 mi); o job processou **51,7 mil eventos/s** em 2 núcleos (5 mi em 96,7 s) | a pergunta de negócio (funil, receita) muda a cada evento; o estágio `stream` consome em micro-lotes |
| **Veracidade** | divergência entre fontes | o preço do evento difere do preço de catálogo em até ±10% (`price_ratio` de 0,8997 a 1,1004); só 9 textos distintos de review em 1,25 mi | não se pode usar o preço de catálogo como receita; o sentimento por léxico tem cobertura limitada |
| **Valor** | receita e conversão | R$ 127,6 milhões em compras; 10,0% dos eventos são compras (16,7% das visualizações) | é o que justifica o investimento na plataforma |

**Cardinalidade e distribuição** (afetam particionamento e *skew*):

- `user_id`: só **50 usuários** distintos, cada um com 99 332 a 100 722 eventos.
  Agrupar ou particionar por usuário gera só 50 chaves: é chave de baixa
  cardinalidade e não serve para particionar arquivos.
- `product_id`: 250 000 produtos, 20 eventos por produto em média (3 a 44): alta
  cardinalidade e sem *skew*, boa chave de *join* distribuído.
- `event_type`: 3 valores, distribuição 60,0% / 30,0% / 10,0%. É a partição
  física da silver porque a maior parte das consultas de receita filtra
  `purchase` e lê só 10% dos dados (`aws-lab/nuvem.md`, seção 3).
- `category`: 5 valores quase uniformes (49 497 a 50 240 produtos cada).

## 2. Estratégia de escalabilidade

**Escolha: escala horizontal (*scale-out*) com processamento em lote
particionado, separando armazenamento (S3) de computação (Glue/Spark), mais
processamento incremental por data de chegada.**

- **Por quê:** o processamento é dominado por leitura e parse de JSON
  (0,24 núcleo·s por MiB, medido). No cenário de 1 TB por base são ~211
  núcleo·hora por execução completa: nenhuma máquina única faz isso numa janela
  diária razoável, mas 20 workers `G.1X` fazem em ~2,8 h. Como as regras da
  silver são por registro (exceto a deduplicação por `event_id`, que é um
  *shuffle* por chave de alta cardinalidade), o trabalho divide bem entre nós.
- **Separar armazenamento de computação:** o S3 guarda os dados 24 h por dia a
  US$ 0,023/GB-mês, e os workers só existem enquanto o job roda (cobrança por
  segundo). Num cluster HDFS fixo, os nós ficariam ligados o tempo todo só para
  guardar o dado.
- **Incremental:** reprocessar 3 TB por dia custaria ≈ US$ 733/mês só de Glue;
  processar só a partição do dia reduz isso a ~1/30.

**Trade-offs**

| Ganho | Custo |
|---|---|
| tempo de parede cai com mais workers | *shuffle* da deduplicação e dos joins atravessa a rede; o ganho não é perfeitamente linear |
| paga só o tempo usado | partida do Glue (~1 min) torna jobs pequenos ineficientes: para 5 mi de eventos, 2 workers bastam |
| S3 elástico e durável | sem localidade de dado: o Spark lê pela rede, ao contrário do HDFS que leva a computação até o bloco |
| incremental | exige raw particionado por data de chegada e controle de reprocessamento (bookmarks) |

**Escala vertical** (uma máquina maior) foi descartada: a amostra cabe em
memória, mas 1 TB de JSON não, e o limite de uma máquina vira teto do negócio.

## 3. Riscos éticos e de privacidade

Norma de referência: **LGPD (Lei nº 13.709/2018)**. Os dados da MercadoFacil
descrevem comportamento de pessoas físicas identificáveis (clientes do
marketplace).

| Dado | Risco | Base na LGPD |
|---|---|---|
| `user_id` + sequência de eventos com `ts` | é **dado pessoal**: o identificador é pseudônimo, mas a trilha de navegação e compras com horário permite reidentificar (50 usuários com ~100 mil eventos cada são perfis muito ricos) | art. 5º, I (dado pessoal); art. 12, §2º (dado usado para formar perfil comportamental é pessoal); art. 13, §4º (pseudonimização) |
| histórico de compras por categoria | permite **inferir dados sensíveis** (ex.: livros religiosos ou de saúde, produtos de farmácia) | art. 5º, II e art. 11 (tratamento de dado sensível) |
| texto livre das reviews | o cliente pode escrever nome, telefone, endereço | art. 6º, III (necessidade) |
| perfilamento por modelo de conversão | decisão automatizada sobre o cliente | art. 20 (direito de revisão de decisões automatizadas) |

**Medidas que eu adotaria**

1. **Finalidade e base legal registradas** para cada uso (art. 6º, I e art. 7º):
   métricas agregadas de receita por execução de contrato/legítimo interesse;
   personalização só com consentimento.
2. **Minimização na gold**: as tabelas de negócio (`receita_por_categoria`,
   `funil_por_categoria`, `vendas_mensais`) já são agregadas e **não têm
   `user_id`**; `vendas_mensais` só expõe a contagem de compradores.
3. **Pseudonimização forte na silver**: trocar `user_id` por HMAC-SHA256 com
   chave guardada fora do lake (Secrets Manager), de forma que analistas
   consultem sem conseguir voltar ao cliente.
4. **Controle de acesso por camada** (seção 4 de `aws-lab/nuvem.md`): raw e
   silver restritos à engenharia; analistas só leem a gold pelo Athena.
5. **Criptografia** em repouso (SSE-S3, já configurada no bucket) e em trânsito
   (HTTPS do S3).
6. **Retenção e eliminação** (art. 15, 16 e 18, VI): lifecycle no raw e processo para
   atender pedido de exclusão do titular (apagar o `user_id` e reprocessar a
   silver a partir do raw filtrado).
7. **Texto das reviews**: mascarar padrões de e-mail, telefone e CPF antes da
   silver; registrar o mascaramento na quarentena de qualidade.
8. **Viés do modelo**: `user_bucket` não deve virar critério de oferta diferente
   por grupo de clientes sem avaliação de impacto (RIPD, art. 38).

## HDFS: blocos e espaço bruto do `events.jsonl` em escala

Tamanho medido: `events.jsonl` em escala = **653 947 457 bytes** =
653 947 457 / 1 048 576 = **623,65 MiB**.

**Blocos** (bloco = 128 MiB):

```
nº de blocos = ⌈ 623,65 / 128 ⌉ = ⌈ 4,872 ⌉ = 5 blocos
             = 4 blocos cheios de 128 MiB + 1 bloco de 623,65 − 4 × 128 = 111,65 MiB
```

**Espaço bruto** (fator de replicação 3):

```
espaço bruto = 623,65 MiB × 3 = 1 870,96 MiB ≈ 1,83 GiB  (1 961 842 371 bytes)
réplicas de bloco no cluster = 5 blocos × 3 = 15
```

O último bloco ocupa só 111,65 MiB em disco: o HDFS não preenche o bloco até
128 MiB, então o espaço bruto é o tamanho do arquivo × 3, não 5 × 128 × 3 =
1 920 MiB.

**O que cada parâmetro garante**

- **Tamanho de bloco (128 MiB):** é a unidade de distribuição e de paralelismo.
  Cada bloco vira um *input split* e uma tarefa de map, então este arquivo gera
  5 mappers. Blocos grandes reduzem o número de objetos que o NameNode guarda em
  memória (metadado por bloco) e amortizam o tempo de busca no disco; blocos
  pequenos demais criariam milhares de tarefas curtas (o mesmo problema que
  ajustei no estágio `wordcount`, limitando o número de splits).
- **Fator de replicação (3):** tolerância a falhas e disponibilidade. Cada bloco
  fica em 3 DataNodes (pela política padrão, 2 no mesmo rack e 1 em outro), então
  o arquivo sobrevive à perda de 2 nós ou de um rack inteiro, e o escalonador
  tem 3 opções de nó para rodar a tarefa **onde o dado está** (localidade). O
  preço é 3× o espaço em disco e 3× a escrita na rede.
