-- For each supplier: wins, and how its awards compare with the estimates (median and the middle half).
-- Price is measured only on tenders with a single award. In a split tender each award is a part of the estimate.
WITH line AS (      -- the source sometimes lists the same award twice, so DISTINCT
    SELECT DISTINCT a.ocid, a.supplier_id, a.amount_inr, b.department, t.value_inr
    FROM award a
    JOIN tender t ON t.ocid = a.ocid
    JOIN buyer b ON b.id = t.buyer_id
    WHERE a.supplier_id IS NOT NULL AND (:department = 'all' OR b.department = :department)
), win AS (
    SELECT supplier_id, COUNT(DISTINCT ocid) AS wins, COUNT(DISTINCT department) AS departments, SUM(amount_inr) AS awarded_inr
    FROM line
    GROUP BY supplier_id
), ratio AS (
    SELECT l.supplier_id, 100.0 * l.amount_inr / l.value_inr AS percent
    FROM line l
    JOIN (SELECT ocid FROM award GROUP BY ocid HAVING COUNT(*) = 1) single ON single.ocid = l.ocid
    WHERE l.amount_inr IS NOT NULL AND l.value_inr IS NOT NULL
), ranked AS (
    SELECT supplier_id, percent,
           ROW_NUMBER() OVER (PARTITION BY supplier_id ORDER BY percent) AS n,
           COUNT(*) OVER (PARTITION BY supplier_id) AS total
    FROM ratio
), spread AS (
    SELECT supplier_id, MAX(total) AS priced,
           MAX(CASE WHEN n = (total + 3) / 4 THEN percent END) AS low_percent,
           AVG(CASE WHEN n IN ((total + 1) / 2, (total + 2) / 2) THEN percent END) AS median_percent,
           MAX(CASE WHEN n = (3 * total + 3) / 4 THEN percent END) AS high_percent
    FROM ranked
    GROUP BY supplier_id
)
SELECT s.id, s.name, w.wins, w.departments, w.awarded_inr, COALESCE(p.priced, 0) AS priced, p.low_percent, p.median_percent, p.high_percent
FROM win w
JOIN supplier s ON s.id = w.supplier_id
LEFT JOIN spread p ON p.supplier_id = w.supplier_id
ORDER BY w.wins DESC, w.awarded_inr DESC, s.id
