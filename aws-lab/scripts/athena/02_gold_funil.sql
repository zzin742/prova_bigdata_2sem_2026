-- Gold: funil de conversão por categoria.
SELECT category, views, carrinhos, compras, pct_view_para_compra, pct_carrinho_para_compra
FROM gold_funil_por_categoria
ORDER BY pct_view_para_compra DESC
