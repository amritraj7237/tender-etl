-- {match} is the only part that differs between the two databases. See search.py.
SELECT t.tender_id, b.state, b.department, t.title, t.description, t.value_inr, t.closing_at, COUNT(*) OVER () AS total
FROM tender t
JOIN buyer b ON b.id = t.buyer_id
WHERE {match}
  AND t.superseded_by IS NULL
  AND t.closing_at >= :open_on
  AND NOT (:open_only AND t.source = 'worldbank' AND t.stage IN ('Cancelled', 'Draft'))
  AND (:state = 'all' OR b.state = :state)
ORDER BY t.closing_at DESC, t.ocid
LIMIT :max_rows
