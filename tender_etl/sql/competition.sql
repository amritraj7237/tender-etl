-- Does the price fall when more firms bid? 6 stands for 6 or more. Single-award tenders only.
WITH ratio AS (
    SELECT CASE WHEN t.bidder_count > 6 THEN 6 ELSE t.bidder_count END AS bidders, 100.0 * a.amount_inr / t.value_inr AS percent
    FROM tender t
    JOIN award a ON a.ocid = t.ocid
    JOIN (SELECT ocid FROM award GROUP BY ocid HAVING COUNT(*) = 1) single ON single.ocid = t.ocid
    WHERE t.bidder_count > 0 AND a.amount_inr IS NOT NULL AND t.value_inr IS NOT NULL
), ranked AS (
    SELECT bidders, percent, ROW_NUMBER() OVER (PARTITION BY bidders ORDER BY percent) AS n, COUNT(*) OVER (PARTITION BY bidders) AS total
    FROM ratio
)
SELECT bidders, MAX(total) AS tenders, AVG(CASE WHEN n IN ((total + 1) / 2, (total + 2) / 2) THEN percent END) AS median_percent
FROM ranked
GROUP BY bidders
ORDER BY bidders
