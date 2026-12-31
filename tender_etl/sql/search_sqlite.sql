CREATE VIRTUAL TABLE IF NOT EXISTS tender_search USING fts5 (ocid UNINDEXED, title, description, tokenize = 'porter unicode61');
