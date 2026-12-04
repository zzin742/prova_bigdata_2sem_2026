# API de consulta (estágio `api`)

Serviço HTTP **somente leitura** sobre as saídas do pipeline. Implementação:
`src/mercadofacil/stages/api.py` (`http.server.ThreadingHTTPServer`, uma thread
por conexão). Testes: `tests/test_api.py`.

## Como subir

```bash
# 1. gerar as saídas que a API lê (exemplo com a amostra)
mkdir -p saida
./run.sh sql      --input data/amostra                   --output saida/revenue_by_category.csv
./run.sh dw       --input saida/revenue_by_category.csv  --output saida/top_categories.csv
./run.sh viz      --input saida/top_categories.csv       --output saida/dashboard_dataset.csv
./run.sh pipeline --input data/amostra                   --output saida/pipeline_summary.json

# 2. subir (primeiro plano, 0.0.0.0, porta padrão 8000)
./run.sh api --input saida               # ou: --port 9000

# no container (sem rede externa; a porta é publicada só para o host)
docker run --rm -p 8000:8000 -v "$PWD/saida:/saida" mercadofacil ./run.sh api --input /saida
```

- **Entrada:** diretório com `revenue_by_category.csv`, `top_categories.csv`,
  `dashboard_dataset.csv` e `pipeline_summary.json`. Os quatro são lidos e
  validados **uma vez** na inicialização; se algum faltar ou estiver ilegível, o
  processo termina com código 1 antes de abrir a porta.
- **Pronta em:** menos de 1 s (não usa Spark). Teste de prontidão: `GET /health`.
- **Encerrar:** `Ctrl+C` (SIGINT) ou SIGTERM (`docker stop`); sai com código 0.
- A API **não escreve nada** em disco.

## Contrato

Todas as respostas são `application/json; charset=utf-8`, em UTF-8, com
**chaves ordenadas**. Barra final é tolerada (`/health/` = `/health`).
O nome da categoria na URL aceita *percent-encoding* (`/receita-por-categoria/cama%20e%20mesa`).

| Método e caminho | Status | Corpo |
|---|---|---|
| `GET /health` | 200 | `{"status": "ok"}` |
| `GET /receita-por-categoria` | 200 | lista de `{"category": str, "revenue": str}` ordenada por `category`; `revenue` com 2 casas |
| `GET /receita-por-categoria/{categoria}` | 200 | `{"category": str, "revenue": str}` |
| | 404 | `{"erro": "categoria não encontrada: <categoria>"}` |
| `GET /top-categorias` | 200 | conteúdo de `dashboard_dataset.csv`: lista de `{"category": str, "pct_share": str, "rank": int, "revenue": str}` ordenada por `rank` |
| `GET /resumo` | 200 | conteúdo de `pipeline_summary.json` |
| `HEAD` em qualquer rota acima | igual ao GET | sem corpo |

### Erros

| Situação | Status | Corpo |
|---|---|---|
| caminho inexistente (qualquer método) | 404 | `{"erro": "caminho inexistente: <caminho>"}` |
| método diferente de GET/HEAD numa rota existente (`POST`, `PUT`, `PATCH`, `DELETE`, `OPTIONS`) | 405 | `{"erro": "método não permitido: <MÉTODO>"}` + cabeçalho `Allow: GET, HEAD` |
| categoria inexistente | 404 | `{"erro": "categoria não encontrada: <categoria>"}` |

## Exemplos (respostas reais com a amostra)

```bash
$ curl -s localhost:8000/health
{"status": "ok"}

$ curl -s localhost:8000/receita-por-categoria
[{"category": "eletronicos", "revenue": "679.58"}, {"category": "livros", "revenue": "885.52"}, {"category": "moda", "revenue": "251.16"}]

$ curl -s localhost:8000/receita-por-categoria/livros
{"category": "livros", "revenue": "885.52"}

$ curl -s -w " [%{http_code}]\n" localhost:8000/receita-por-categoria/games
{"erro": "categoria não encontrada: games"} [404]

$ curl -s localhost:8000/top-categorias
[{"category": "livros", "pct_share": "48.76", "rank": 1, "revenue": "885.52"}, {"category": "eletronicos", "pct_share": "37.42", "rank": 2, "revenue": "679.58"}, {"category": "moda", "pct_share": "13.83", "rank": 3, "revenue": "251.16"}]

$ curl -s localhost:8000/resumo
{"categorias_ranqueadas": ["livros", "eletronicos", "moda"], "event_counts": {"add_to_cart": 14, "purchase": 6, "view": 40}, "ml_accuracy": 0.9444, "products_por_categoria": {"eletronicos": 4, "livros": 3, "moda": 3}, "sentiment_counts": {"neg": 10, "neu": 3, "pos": 2}, "top_category": "livros", "usuarios_com_receita": 6}

$ curl -s -w " [%{http_code}]\n" localhost:8000/nada
{"erro": "caminho inexistente: /nada"} [404]

$ curl -s -X POST -w " [%{http_code}]\n" localhost:8000/health
{"erro": "método não permitido: POST"} [405]
```

Em Python:

```python
import json, urllib.request
with urllib.request.urlopen("http://localhost:8000/top-categorias") as r:
    for linha in json.load(r):
        print(linha["rank"], linha["category"], linha["revenue"], linha["pct_share"])
```

## Concorrência

`ThreadingHTTPServer` atende cada conexão numa thread. Os dados ficam em
estruturas imutáveis (tuplas e um `dataclass(frozen=True)`) carregadas antes de
abrir a porta, então as threads só leem: não há lock nem condição de corrida.
`tests/test_api.py::test_requisicoes_concorrentes` dispara requisições em
paralelo e confere que todas recebem a resposta certa;
`test_processo_real_via_run_sh` sobe a API como processo separado pelo
`./run.sh`, espera o `/health` e a encerra com SIGTERM.

## Lugar na arquitetura

A API é a camada de **serviço** do desenho em `docs/img/arquitetura.png`: lê as
saídas de `sql`, `dw`, `viz` e `pipeline` e as entrega a dashboards e clientes
HTTP.
