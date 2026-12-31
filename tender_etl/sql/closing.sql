-- Tenders a bidder could still answer on :day_start, closing before :window_end.
-- A tender is hidden only if the notice that replaces it was already published by then.
-- A live notice is hidden once it is cancelled. The state files give only the final stage, so there it proves nothing.
SELECT t.tender_id, b.state, b.department, t.title, t.value_inr, t.closing_at, t.closing_basis
FROM tender t
JOIN buyer b ON b.id = t.buyer_id
LEFT JOIN tender newer ON newer.ocid = t.superseded_by
WHERE t.closing_at >= :day_start
  AND t.closing_at < :window_end
  AND t.published_at < :day_end
  AND (newer.ocid IS NULL OR newer.published_at >= :day_end)
  AND NOT (t.source = 'worldbank' AND t.stage IN ('Cancelled', 'Draft'))
  AND (:state = 'all' OR b.state = :state)
ORDER BY t.closing_at, t.ocid
