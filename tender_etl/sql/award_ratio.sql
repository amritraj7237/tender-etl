-- For each department: the first award as a percentage of the estimate, and its median.
-- PostgreSQL has percentile_cont for medians and SQLite does not, so the middle rows are picked by number.
WITH first_award AS (
    SELECT ocid, amount_inr, ROW_NUMBER() OVER (PARTITION BY ocid ORDER BY award_no) AS n
    FROM award
    WHERE amount_inr IS NOT NULL
), ratio AS (
    SELECT b.state, b.department, 100.0 * a.amount_inr / t.value_inr AS percent
    FROM tender t
    JOIN first_award a ON a.ocid = t.ocid AND a.n = 1
    JOIN buyer b ON b.id = t.buyer_id
    WHERE t.value_inr IS NOT NULL
), ranked AS (
    SELECT state, department, percent,
           ROW_NUMBER() OVER (PARTITION BY state, department ORDER BY percent) AS n,
           COUNT(*) OVER (PARTITION BY state, department) AS total
    FROM ratio
)
SELECT state, department,
       MAX(total) AS tenders,
       AVG(CASE WHEN n IN ((total + 1) / 2, (total + 2) / 2) THEN percent END) AS median_percent,
       SUM(CASE WHEN percent < 50 THEN 1 ELSE 0 END) AS below_50,
       SUM(CASE WHEN percent > 150 THEN 1 ELSE 0 END) AS above_150
FROM ranked
GROUP BY state, department
HAVING MAX(total) >= :min_tenders
ORDER BY tenders DESC, department
