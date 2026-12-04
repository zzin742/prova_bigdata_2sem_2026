-- Gold: receita por categoria (mesma regra do estágio sql), maior receita primeiro.
SELECT category, revenue, compras
FROM gold_receita_por_categoria
ORDER BY revenue DESC
