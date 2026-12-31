CREATE TABLE IF NOT EXISTS buyer (
    id          TEXT PRIMARY KEY,
    state       TEXT NOT NULL,
    name        TEXT NOT NULL,
    department  TEXT NOT NULL
);

-- One row per tender id, always the newest version.
CREATE TABLE IF NOT EXISTS tender (
    ocid           TEXT PRIMARY KEY,
    tender_id      TEXT NOT NULL,
    source         TEXT NOT NULL,
    buyer_id       TEXT NOT NULL REFERENCES buyer (id),
    title          TEXT NOT NULL,
    description    TEXT,             -- only when it says more than the title
    reference      TEXT,
    value_inr      BIGINT CHECK (value_inr > 0),
    bidder_count   INTEGER CHECK (bidder_count >= 0),
    published_at   TIMESTAMP NOT NULL,
    closing_at     TIMESTAMP NOT NULL,
    closing_basis  TEXT NOT NULL,
    stage          TEXT,
    release_date   TEXT NOT NULL,
    content_hash   TEXT NOT NULL,
    superseded_by  TEXT REFERENCES tender (ocid),
    CHECK (closing_at >= published_at)
);

-- Every version ever loaded, so an amendment never loses the old value or date.
CREATE TABLE IF NOT EXISTS tender_version (
    ocid          TEXT NOT NULL REFERENCES tender (ocid),
    version_no    INTEGER NOT NULL,
    release_date  TEXT NOT NULL,
    title         TEXT NOT NULL,
    value_inr     BIGINT,
    published_at  TIMESTAMP NOT NULL,
    closing_at    TIMESTAMP NOT NULL,
    stage         TEXT,
    content_hash  TEXT NOT NULL,
    PRIMARY KEY (ocid, version_no)
);

CREATE TABLE IF NOT EXISTS supplier (
    id    TEXT PRIMARY KEY,
    name  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS award (
    ocid         TEXT NOT NULL REFERENCES tender (ocid),
    award_no     INTEGER NOT NULL,
    supplier_id  TEXT REFERENCES supplier (id),
    amount_inr   BIGINT CHECK (amount_inr > 0),
    award_date   DATE,
    PRIMARY KEY (ocid, award_no)
);

-- The data quality log. One row per problem per source row.
CREATE TABLE IF NOT EXISTS issue (
    source    TEXT NOT NULL,
    raw_id    TEXT NOT NULL,
    reason    TEXT NOT NULL,
    severity  TEXT NOT NULL CHECK (severity IN ('rejected', 'flagged', 'repaired')),
    detail    TEXT NOT NULL,
    PRIMARY KEY (source, raw_id, reason)
);

CREATE INDEX IF NOT EXISTS tender_closing ON tender (closing_at);
CREATE INDEX IF NOT EXISTS tender_tender_id ON tender (tender_id);
-- Only the replaced notices, about 3 in 100. A full index makes SQLite think "not replaced" is rare, and use it.
CREATE INDEX IF NOT EXISTS tender_superseded_by ON tender (superseded_by) WHERE superseded_by IS NOT NULL;
CREATE INDEX IF NOT EXISTS award_supplier ON award (supplier_id);
