-- English word forms without the stop word list. The built-in 'english' setup drops "a" and "i", which turns
-- "A/C" into "C" and makes "I.T." match nothing.
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_ts_config WHERE cfgname = 'tender_english' AND cfgnamespace = current_schema()::regnamespace) THEN
        CREATE TEXT SEARCH DICTIONARY tender_stem (TEMPLATE = snowball, LANGUAGE = english);
        CREATE TEXT SEARCH CONFIGURATION tender_english (COPY = pg_catalog.english);
        ALTER TEXT SEARCH CONFIGURATION tender_english ALTER MAPPING REPLACE pg_catalog.english_stem WITH tender_stem;
    END IF;
END $$;

-- PostgreSQL keeps this column up to date by itself. Punctuation becomes a space first, because its parser
-- reads "C/O" as a file path.
ALTER TABLE tender ADD COLUMN IF NOT EXISTS search tsvector GENERATED ALWAYS AS (
    to_tsvector('tender_english', regexp_replace(title || ' ' || COALESCE(description, ''), '[^[:alnum:]]+', ' ', 'g'))) STORED;
CREATE INDEX IF NOT EXISTS tender_search ON tender USING gin (search);
