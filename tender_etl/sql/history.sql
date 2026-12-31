-- Walk back to the first notice in the chain, then forward to the last one.
WITH RECURSIVE back AS (
    SELECT ocid FROM tender WHERE tender_id = :tender_id
    UNION
    SELECT t.ocid FROM tender t JOIN back ON t.superseded_by = back.ocid
), chain AS (
    SELECT ocid FROM back
    UNION
    SELECT t.superseded_by FROM tender t JOIN chain ON t.ocid = chain.ocid WHERE t.superseded_by IS NOT NULL
)
SELECT t.tender_id, t.title, t.value_inr, t.published_at, t.closing_at, t.closing_basis, t.stage, t.superseded_by
FROM tender t
JOIN chain ON chain.ocid = t.ocid
ORDER BY t.published_at, t.ocid
