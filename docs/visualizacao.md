# Visualização

Os gráficos usam as saídas dos estágios sobre o **dataset em escala** (5 milhões
de eventos), não a amostra: na amostra há só 6 compras e 3 categorias, e um
gráfico com 6 pontos não sustenta conclusão de negócio.

Gerados por [`gerar_graficos.py`](gerar_graficos.py) (matplotlib), a partir de
`dashboard_dataset.csv` (estágio `viz`) e `event_counts.csv` (estágio
`stream`):

```bash
./run.sh pipeline ...            # ou os estágios sql -> dw -> viz e stream
pip install matplotlib==3.8.4    # só para gerar as imagens; não faz parte do container
python docs/gerar_graficos.py --saidas <diretório com as saídas>
```

## Gráfico 1: receita por categoria

![Receita por categoria](img/receita_por_categoria.png)

- **Pergunta de negócio:** a receita depende de poucas categorias? (Se sim,
  uma ruptura de estoque ou um problema com fornecedores numa categoria vira
  risco para o faturamento inteiro.)
- **Leitura:** não. As 5 categorias ficam entre 19,66% e 20,20% da receita
  (R$ 25,08 mi a R$ 25,77 mi); a diferença entre a primeira (casa) e a última
  (esporte) é de só 2,7%. O ranking do estágio `dw` existe, mas é frágil: uma
  variação de 0,5% muda a ordem.
- **Por que este tipo:** barras horizontais comparam magnitudes com a mesma
  linha de base (zero), e o olho compara comprimentos com precisão. A barra
  começa em zero de propósito: um eixo truncado em 25 mi faria uma diferença
  de 2,7% parecer o dobro. Barras na horizontal deixam o nome da categoria
  legível sem girar texto, e o rótulo ao lado de cada barra traz o valor exato
  e o `pct_share`. Descartei o gráfico de pizza: com 5 fatias quase iguais, o
  olho não distingue 19,7% de 20,2%.

## Gráfico 2: funil de eventos

![Funil de eventos](img/funil_eventos.png)

- **Pergunta de negócio:** em que etapa da jornada o marketplace perde mais
  clientes: entre visualizar e pôr no carrinho, ou entre o carrinho e a compra?
- **Leitura:** a maior perda é entre visualização e carrinho: só 49,9% das
  visualizações viram carrinho (3,00 mi → 1,50 mi). Do carrinho para a compra
  ficam 33,4% (1,50 mi → 0,50 mi). No fim, 16,7% das visualizações viram
  compra, cerca de 1 compra para cada 6 visualizações. Ação sugerida: atacar a
  página de produto (preço, fotos, frete) antes do checkout.
- **Por que este tipo:** barras horizontais ordenadas na sequência do funil,
  todas a partir de zero, mostram ao mesmo tempo o volume de cada etapa e a
  queda entre elas. O rótulo em percentual da etapa inicial dá a taxa de
  conversão acumulada sem um segundo eixo. Descartei o "funil" desenhado em
  trapézios: a largura do trapézio distorce a proporção e dificulta ler o valor.

## Escolhas comuns aos dois gráficos

- Uma só cor (a série é uma só; cor não carrega informação, então não há
  legenda) e grade discreta, para o dado aparecer antes da decoração.
- Título com a **conclusão**, não com o nome da métrica.
- Fonte dos dados no rodapé de cada imagem.
