-- Which departments publish the same tender again most often.
SELECT b.state, b.department,
       COUNT(*) AS notices,
       SUM(CASE WHEN t.superseded_by IS NOT NULL THEN 1 ELSE 0 END) AS replaced
FROM tender t
JOIN buyer b ON b.id = t.buyer_id
GROUP BY b.state, b.department
HAVING COUNT(*) >= :min_notices
   AND SUM(CASE WHEN t.superseded_by IS NOT NULL THEN 1 ELSE 0 END) > 0
ORDER BY 1.0 * SUM(CASE WHEN t.superseded_by IS NOT NULL THEN 1 ELSE 0 END) / COUNT(*) DESC, b.department
