-- Modelo dimensional da MercadoFacil (esquema estrela).
-- Dialeto: SQL ANSI (validado em SQLite carregando o dataset em escala). Para o Athena,
-- as mesmas tabelas viram CREATE EXTERNAL TABLE em Parquet (sem PK/FK).

-- ---------------------------------------------------------------- dimensões
CREATE TABLE dim_data (
    data_sk        INTEGER     PRIMARY KEY,      -- yyyymmdd, ex.: 20240101
    data           DATE        NOT NULL UNIQUE,
    ano            SMALLINT    NOT NULL,
    trimestre      SMALLINT    NOT NULL CHECK (trimestre BETWEEN 1 AND 4),
    mes            SMALLINT    NOT NULL CHECK (mes BETWEEN 1 AND 12),
    ano_mes        CHAR(7)     NOT NULL,          -- '2024-01'
    dia            SMALLINT    NOT NULL,
    dia_semana     SMALLINT    NOT NULL,          -- 1 = domingo ... 7 = sábado
    fim_de_semana  BOOLEAN     NOT NULL
);

CREATE TABLE dim_produto (
    produto_sk       INTEGER       PRIMARY KEY,   -- chave substituta
    product_id       INTEGER       NOT NULL,      -- chave natural (origem)
    category         VARCHAR(40)   NOT NULL,
    brand            VARCHAR(40)   NOT NULL,
    title            VARCHAR(200)  NOT NULL,
    preco_catalogo   DECIMAL(12,2) NOT NULL,
    -- SCD tipo 2: preço e categoria mudam com o tempo
    valido_de        DATE          NOT NULL,
    valido_ate       DATE          NOT NULL DEFAULT '9999-12-31',
    versao_atual     BOOLEAN       NOT NULL DEFAULT TRUE
);
CREATE INDEX ix_dim_produto_nk ON dim_produto (product_id, versao_atual);

CREATE TABLE dim_usuario (
    usuario_sk     INTEGER      PRIMARY KEY,
    user_hash      CHAR(64)     NOT NULL UNIQUE,  -- HMAC-SHA256 do user_id (LGPD)
    user_bucket    SMALLINT     NOT NULL          -- user_id % 10 (segmento de teste A/B)
);

CREATE TABLE dim_tipo_evento (
    tipo_evento_sk  SMALLINT     PRIMARY KEY,
    event_type      VARCHAR(20)  NOT NULL UNIQUE, -- view, add_to_cart, purchase
    etapa_funil     SMALLINT     NOT NULL,        -- 1, 2, 3 (ordem do funil)
    gera_receita    BOOLEAN      NOT NULL
);

-- ------------------------------------------------------------------ fatos
-- Grão: UM evento de navegação/compra (uma linha por event_id).
CREATE TABLE fato_eventos (
    event_id         VARCHAR(20)   PRIMARY KEY,   -- dimensão degenerada
    data_sk          INTEGER       NOT NULL REFERENCES dim_data (data_sk),
    produto_sk       INTEGER       NOT NULL REFERENCES dim_produto (produto_sk),
    usuario_sk       INTEGER       NOT NULL REFERENCES dim_usuario (usuario_sk),
    tipo_evento_sk   SMALLINT      NOT NULL REFERENCES dim_tipo_evento (tipo_evento_sk),
    ts               BIGINT        NOT NULL,      -- epoch em segundos (ordem fina no dia)
    hora_do_dia      SMALLINT      NOT NULL CHECK (hora_do_dia BETWEEN 0 AND 23),
    -- medidas
    qtd_eventos      SMALLINT      NOT NULL DEFAULT 1,   -- aditiva
    preco_evento     DECIMAL(12,2) NOT NULL,             -- não aditiva entre tipos
    valor_receita    DECIMAL(12,2) NOT NULL,             -- = preco_evento se purchase, senão 0 (aditiva)
    variacao_preco   DECIMAL(12,2) NOT NULL              -- preco_evento - preco_catalogo (aditiva)
);
CREATE INDEX ix_fato_eventos_data ON fato_eventos (data_sk);
CREATE INDEX ix_fato_eventos_produto ON fato_eventos (produto_sk);

-- Grão: UMA avaliação (review) de um produto.
CREATE TABLE fato_avaliacoes (
    review_id        VARCHAR(20)   PRIMARY KEY,
    produto_sk       INTEGER       NOT NULL REFERENCES dim_produto (produto_sk),
    rating           SMALLINT      NOT NULL CHECK (rating BETWEEN 1 AND 5),
    qtd_tokens       SMALLINT      NOT NULL,
    sentimento       VARCHAR(3)    NOT NULL CHECK (sentimento IN ('pos', 'neu', 'neg'))
);

-- ------------------------------------------------------ consulta analítica
-- Pergunta de negócio: "Em 2025, por categoria e trimestre, quanto do funil
-- vira compra, qual o ticket médio e qual a receita? Quais categorias
-- convertem melhor no último trimestre?"
SELECT
    p.category,
    d.trimestre,
    SUM(CASE WHEN t.event_type = 'view'     THEN f.qtd_eventos ELSE 0 END) AS visualizacoes,
    SUM(CASE WHEN t.event_type = 'purchase' THEN f.qtd_eventos ELSE 0 END) AS compras,
    ROUND(100.0 * SUM(CASE WHEN t.event_type = 'purchase' THEN f.qtd_eventos ELSE 0 END)
          / NULLIF(SUM(CASE WHEN t.event_type = 'view' THEN f.qtd_eventos ELSE 0 END), 0), 2)
                                                                       AS pct_conversao,
    SUM(f.valor_receita)                                               AS receita,
    ROUND(SUM(f.valor_receita)
          / NULLIF(SUM(CASE WHEN t.gera_receita THEN f.qtd_eventos ELSE 0 END), 0), 2)
                                                                       AS ticket_medio,
    RANK() OVER (PARTITION BY d.trimestre ORDER BY
          SUM(CASE WHEN t.event_type = 'purchase' THEN f.qtd_eventos ELSE 0 END) * 1.0
          / NULLIF(SUM(CASE WHEN t.event_type = 'view' THEN f.qtd_eventos ELSE 0 END), 0) DESC)
                                                                       AS rank_conversao_no_trimestre
FROM fato_eventos f
JOIN dim_data        d ON d.data_sk        = f.data_sk
JOIN dim_produto     p ON p.produto_sk     = f.produto_sk
JOIN dim_tipo_evento t ON t.tipo_evento_sk = f.tipo_evento_sk
WHERE d.ano = 2025
GROUP BY p.category, d.trimestre
ORDER BY d.trimestre, rank_conversao_no_trimestre;
