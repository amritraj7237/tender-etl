-- Where one supplier wins, and its share of each department's awarded tenders.
WITH win AS (
    SELECT DISTINCT b.department, a.ocid, a.supplier_id
    FROM award a
    JOIN tender t ON t.ocid = a.ocid
    JOIN buyer b ON b.id = t.buyer_id
    WHERE a.supplier_id IS NOT NULL
)
SELECT department, COUNT(DISTINCT CASE WHEN supplier_id = :supplier_id THEN ocid END) AS wins, COUNT(DISTINCT ocid) AS tenders
FROM win
GROUP BY department
HAVING COUNT(DISTINCT CASE WHEN supplier_id = :supplier_id THEN ocid END) > 0
ORDER BY wins DESC, department
