-- Every tender one supplier won, newest first. No percentage for a tender with more than one award.
SELECT DISTINCT t.closing_at, t.tender_id, b.department, t.title, t.value_inr, a.amount_inr, t.bidder_count,
       CASE WHEN (SELECT COUNT(*) FROM award x WHERE x.ocid = t.ocid) = 1 THEN 100.0 * a.amount_inr / t.value_inr END AS percent
FROM award a
JOIN tender t ON t.ocid = a.ocid
JOIN buyer b ON b.id = t.buyer_id
WHERE a.supplier_id = :supplier_id
ORDER BY t.closing_at DESC, t.tender_id, a.amount_inr
