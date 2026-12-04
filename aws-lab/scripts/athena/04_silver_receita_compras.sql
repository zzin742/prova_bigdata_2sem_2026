-- Organização B (silver_events): Parquet + Snappy, particionado por event_type.
-- O filtro na coluna de partição faz o Athena ler só event_type=purchase/.
SELECT COUNT(*) AS compras, SUM(price) AS receita
FROM silver_events
WHERE event_type = 'purchase'
