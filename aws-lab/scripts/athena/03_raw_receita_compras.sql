-- Organização A (raw_events): JSON Lines sem partição. Mesma pergunta da 04.
SELECT COUNT(*) AS compras, SUM(price) AS receita
FROM raw_events
WHERE event_type = 'purchase'
