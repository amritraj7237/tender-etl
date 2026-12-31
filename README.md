# tender-etl

Takes 38,023 public Indian tender records from two states, in two different formats, and loads them into one PostgreSQL or SQLite database.

- **Every bad row has a reason.** Nothing is dropped silently. See the [data quality report](reports/data_quality.md).
- **Re-issued tenders are linked.** 1,296 notices were later published again under a new id.
- **Running it twice changes nothing.** If a tender is amended, the row is updated and the old version is kept.

## Run it

Needs Python 3.10 or newer. SQLite is built in, so there is nothing to install:

```
python -m tender_etl fetch
python -m tender_etl load
python -m tender_etl closing --as-of 2019-08-01
```

`fetch` downloads 2.8 MB. For PostgreSQL, install the driver and set `DATABASE_URL` before `load`:

```
pip install "psycopg[binary]"
export DATABASE_URL=postgresql://user:password@localhost:5432/tenders      # Linux, macOS
$env:DATABASE_URL = "postgresql://user:password@localhost:5432/tenders"    # PowerShell
```

## Output

`python -m tender_etl load`

```
Database: tenders.db

Source             Read    New  Changed  Unchanged  Rejected
Assam             34232  34229        0          0         3
Himachal Pradesh   3791   3791        0          0         0

1,296 tenders were re-issued under a new id and now point to the newer notice.
141 notices are listed more than once on one day. Kept apart and flagged.

Data quality report: reports/data_quality.md (every row: reports/data_quality_rows.csv)
```

`python -m tender_etl closing --as-of 2019-08-01 --limit 5`. The data ends in 2022, so `--as-of` picks the day to look from.

```
173 tenders close between 2019-08-01 and 2019-08-15

Closes            Days           Value  Tender             Department                        Title
2019-08-01 11:00     0       not given  2019_HFWD_13660_1  Health and Family Welfare Dep...  Supply and Installation of Instruments Equipment...
2019-08-01 11:00     0  Rs 1,00,00,000  2019_PWD_13659_1   Public Works Roads Department     Untied Fund/ TSRD / 2018-19
2019-08-01 11:30     0       not given  2019_ASTC_12935_1  Assam State Transport Corpora...  ASTC Vehicle Tracking RFP
2019-08-01 11:30     0    Rs 63,93,777  2019_BoTC_13661_1  Bodoland Territorial Council      CRD/ 2019-20/29 Construction of road from Koilamo...
2019-08-01 11:30     0    Rs 30,37,010  2019_BoTC_13663_1  Bodoland Territorial Council      CRD/ 2019-20/30 Construction of road with earth f...
... 168 more, use --limit

Assam does not publish a closing date. Its rows use the bid opening time, which is at or after closing.
```

`python -m tender_etl history 2016_HFWD_1323_7`

```
Supply and Installation of Mammography machine at Jorhat Medical College and Hospital, Jorhat, Assam

Tender            Published   Closes         Value  Stage
2016_HFWD_1323_2  2016-12-27  2017-01-11  Rs 8,000  Technical Evaluation
2016_HFWD_1323_3  2017-01-23  2017-02-06  Rs 8,000  Technical Bid Opening
2016_HFWD_1323_6  2017-03-06  2017-03-27  Rs 8,000  To be Opened
2016_HFWD_1323_7  2017-03-18  2017-03-27  Rs 8,000  To be Opened
```

`python -m tender_etl award-ratio`, Himachal Pradesh only, because Assam publishes no awards:

```
Department                        Tenders  Median award / estimate %  Below 50%  Above 150%
PWD                                  2050                      114.6         24         173
HP Irrigation and Public Health      1125                      112.1         22         156
Directorate of Urban Development      176                      151.6          3          93
Municipal Corporation Shimla          122                      128.0          0          20
```

`python -m tender_etl reissued --limit 5`

```
Department                                        Notices  Replaced  Share %
Principal Secretary- P and RD- Assam Secretariat      331       104     31.4
Department of Cultural Affairs                        163        40     24.5
Guwahati Municipal Corporation                        878       132     15.0
Health and Family Welfare Department                  718        95     13.2
Pr. Chief Conservator of Forest and Head of F...      244        32     13.1
```

## What I found in the data

**Assam's published dates have day and month swapped.** It happens whenever the day is 1 to 12.

| Day in the published date | Rows | Published after bids were opened |
|---|---:|---:|
| 13 to 31 | 20,790 | 0 |
| 1 to 12, as written | 13,442 | 6,518 |
| 1 to 12, swapped back | 13,442 | 1 |

The pipeline swaps them back and logs each one. The row that is still impossible is rejected.

**3,990 Assam tenders have a value of zero or none at all**, and 16 more have one below Rs 1,000. They are loaded with an empty value, so they can't pull an average down.

**The same tender comes back under a new id, with no link to the old one.** Counting every notice adds the same work twice: the 1,296 replaced notices carry Rs 6,437 crore of estimates.

## How re-issued tenders are linked

Nothing in the data says "this replaces that", so this is my rule and not an official link. A notice replaces an older one when all of these match and it was published on a later day:

- buyer
- title, ignoring case, punctuation and words like "Re-Tender"
- reference number
- estimated value

Three cases are left alone on purpose:

- **Different values.** Those are separate works under one notice.
- **Two copies on the same day.** They are flagged for a person to check.
- **The older one was already awarded.** The same words again are a repeat purchase.

As a check, 1,067 of the 1,296 newer notices came out after the older one's bids were due to be opened. That fits a failed tender being called again.

## Tables

| Table | One row per |
|---|---|
| `tender` | tender id, newest version. `superseded_by` points to the next notice |
| `tender_version` | version of a tender ever loaded |
| `buyer`, `supplier`, `award` | office, company, award |
| `issue` | problem found in a source row, with the reason |

A load is one transaction, so a crash leaves the database as it was. The index on `closing_at` took the closing query from 6.5 ms to 0.5 ms on PostgreSQL 17 (`EXPLAIN ANALYZE`, one run each).

## Limits

- The data is historical. Himachal Pradesh covers 2012 to 2020 and Assam 2016 to 2022, and neither is updated any more.
- Assam has no closing date, so the bid opening time stands in for it.
- Himachal times are marked as UTC, but they all fall between 9:00 and 18:59, so I read them as Indian time.
- A wrong value above Rs 1,000 isn't caught. The mammography machine above is listed at Rs 8,000.
- An award far above the estimate can be a real price, a wrong estimate or a rate contract. The query shows it and doesn't say which.
- One load at a time. Two running together aren't handled.

## Tests

```
pip install -e ".[dev]"
pytest
```

The database tests run twice, on SQLite and on PostgreSQL. The PostgreSQL half is skipped unless `TENDER_TEST_PG_URL` is set. It works in a temporary schema and removes it afterwards. The README check needs the real files, so run `fetch` first.

The rows in `tests/fixtures` are real records cut down to the fields used here, with supplier names replaced.

## Data credits

- **Himachal Pradesh:** CivicDataLab, [Open Contracting Data Registry](https://data.open-contracting.org/en/publication/77), CC BY 4.0.
- **Assam:** Finance Department, Government of Assam, with CivicDataLab, from [data.gov.in](https://data.gov.in/catalog/assam-public-procurement-data) through the [Open Contracting Data Registry](https://data.open-contracting.org/en/publication/131), Government Open Data License - India.

I changed the data as described above. The publishers don't endorse this project.
