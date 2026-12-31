-- For each department: how many suppliers win, how many win again, and how much the biggest five hold.
-- A win is a tender whose award names the supplier. A tender split between two suppliers is a win for both.
WITH win AS (
    SELECT DISTINCT b.state, b.department, a.ocid, a.supplier_id
    FROM award a
    JOIN tender t ON t.ocid = a.ocid
    JOIN buyer b ON b.id = t.buyer_id
    WHERE a.supplier_id IS NOT NULL
), tally AS (
    SELECT state, department, supplier_id, COUNT(*) AS wins,
           ROW_NUMBER() OVER (PARTITION BY state, department ORDER BY COUNT(*) DESC, supplier_id) AS place
    FROM win
    GROUP BY state, department, supplier_id
)
SELECT w.state, w.department,
       COUNT(DISTINCT w.ocid) AS tenders,
       COUNT(DISTINCT w.supplier_id) AS suppliers,
       COUNT(DISTINCT CASE WHEN y.wins > 1 THEN w.supplier_id END) AS repeat_winners,
       100.0 * COUNT(DISTINCT CASE WHEN y.wins > 1 THEN w.ocid END) / COUNT(DISTINCT w.ocid) AS repeat_share,
       100.0 * COUNT(DISTINCT CASE WHEN y.place <= 5 THEN w.ocid END) / COUNT(DISTINCT w.ocid) AS top5_share
FROM win w
JOIN tally y ON y.state = w.state AND y.department = w.department AND y.supplier_id = w.supplier_id
GROUP BY w.state, w.department
HAVING COUNT(DISTINCT w.ocid) >= :min_tenders
ORDER BY tenders DESC, w.department
