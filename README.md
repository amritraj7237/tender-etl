# tender-etl

Collects public Indian tenders from three sources, in three formats, and loads them into one PostgreSQL or SQLite database: 38,023 archived records from Assam and Himachal Pradesh, and live notices from the World Bank's API.

- **It shows who wins.** Repeat winners per department, how concentrated the wins are, and award against estimate for each supplier.
- **Search takes about a millisecond.** For words that few tenders use, the full text index is 25 to 140 times faster than `LIKE` on 45,133 tenders.
- **The live download survives a crash.** It continues from the last saved page and keeps every raw answer.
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

`fetch` downloads the two archives, 2.8 MB. To add tenders that are open today:

```
python -m tender_etl ingest
python -m tender_etl load
python -m tender_etl closing
```

`ingest` makes 16 requests, one a second at most. For PostgreSQL, install the driver and set `DATABASE_URL` before `load`:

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

## Who wins

`python -m tender_etl bidders --limit 5`, Himachal Pradesh only:

```
Who wins, by department. A win is an awarded tender that names the supplier.

Department                        Tenders  Suppliers  Won twice or more  Their share %  Top 5 share %
PWD                                  2028        926                410           75.7            6.3
HP Irrigation and Public Health      1129        584                257           75.9            8.1
Directorate of Urban Development      178         85                 41           82.0           24.7
Municipal Corporation Shimla          119         74                 19           53.8           28.6

Bidders and price. Tenders with a single award.

Bidders    Tenders  Median award / estimate %
1              124                      125.4
2              812                      119.1
3              877                      118.5
4              551                      114.5
5              390                      107.8
6 or more      777                      105.0

Firms with the most wins

Name                                Wins  Departments          Awarded  Priced  Median award / estimate %  Middle half
Dogra Construction Company Pvt Ltd    24            1  Rs 53,86,16,234      15                      138.6  115.1 to 154.3
ABTAR SINGH AND COMPANY               24            1   Rs 3,66,00,242      24                       98.4  82.2 to 119.9
M/s.Pawan Kumar Sharma                17            1   Rs 4,91,15,775       1
HYDRAULIC ENGINEERING COMPANY         15            2  Rs 19,40,34,188      12                      159.5  133.8 to 171.0
SHARMA ELECTRICAL CO.                 15            1   Rs 4,58,80,947      15                      100.0  98.3 to 100.6

1,340 of 1,710 supplier names look like a person's name, and one name can be several people.
They count in the department table but are not listed here. Use --all-names to see them.
```

**More bidders, lower price.** With one bidder the median award is 125.4% of the estimate. With six or more it is 105.0%. That is a pattern in the data and not proof of the cause.

`python -m tender_etl bidders --supplier "hydraulic engineering" --limit 3` shows one supplier. `--department "irrigation"` lists the top firms of one department.

```
HYDRAULIC ENGINEERING COMPANY: 15 wins, Rs 19,40,34,188 awarded
Award / estimate: median 159.5%, middle half 133.8 to 171.0, from 12 tenders with a single award

Department                       Wins  Awarded tenders  Share %
HP Irrigation and Public Health    14             1129      1.2
Municipal Corporation Shimla        1              119      0.8

Closed      Tender                  Estimate         Award      %  Bidders  Title
2020-02-24  2020_HPIPH_34744_2  Rs 35,89,806  Rs 59,45,255  165.6        4  Providing LWSS Charna and Group of villag...
2019-08-09  2019_HPIPH_30295_2   Rs 3,03,750   Rs 3,21,700  105.9        2  LIS to CAD Mainthapal in GP KalaAmb in Te...
2019-07-05  2019_HPIPH_29540_1  Rs 19,80,853  Rs 26,50,598  133.8        2  Providing LWSS to village Shalamoo and Ba...
```

How to read these numbers:

- **Share counts tenders, not money.** The denominator is the tenders in that department whose award names a supplier.
- **Price uses only tenders with a single award.** In a split tender each award is a part of the estimate. A median needs at least five of them, otherwise it stays empty.
- **The source gives a name and no company number.** Spellings such as "Pvt Ltd" and "Private Limited" are merged. Names that only look alike are not.
- **It shows winners, not every bidder.** The source gives the number of bidders but not who lost.

## Search

`python -m tender_etl search "solar light" --limit 5` looks in titles and descriptions:

```
49 tenders match

Closes             Value  Tender             Department                    Title
2022-06-21  Rs 31,38,674  2022_BoTC_25805_1  Bodoland Territorial Council  Supply and installation of 15 Watt Solar Street Light at...
2022-06-21  Rs 46,19,846  2022_BoTC_25806_1  Bodoland Territorial Council  Supply and installation of 15 Watt Solar Street Light at...
2022-06-21  Rs 50,78,304  2022_BoTC_25808_1  Bodoland Territorial Council  Supply and installation of 15 Watt Solar Street Light at...
2022-06-21  Rs 73,00,062  2022_BoTC_25809_1  Bodoland Territorial Council  Supply and installation of 15 Watt Solar Street Light at...
2022-06-21  Rs 26,09,684  2022_BoTC_25812_1  Bodoland Territorial Council  Supply and installation of 15 Watt Solar Street Light at...
... 44 more, use --limit
```

It also takes `"exact phrases"`, `cctv OR television` and `-word`, and `--state` and `--open-on 2026-12-31` narrow it down. SQLite uses FTS5. PostgreSQL uses a `tsvector` column with a GIN index. I compared 24 searches on the two databases and both returned the same tenders.

### How fast

`python benchmarks/search_speed.py` runs the same query with `LIKE` and with the index. Median of 9 runs on my laptop, 31 December 2026, with the live notices loaded. Your times will differ:

| Search | Tenders found | SQLite `LIKE` | SQLite index | PostgreSQL `LIKE` | PostgreSQL index |
|---|---:|---:|---:|---:|---:|
| `solar light` | 49 | 57.6 ms | 0.6 ms | 33.9 ms | 0.8 ms |
| `bituminous concrete` | 309 | 55.9 ms | 1.9 ms | 35.3 ms | 1.4 ms |
| `ambulance` | 33 | 69.7 ms | 0.5 ms | 35.6 ms | 0.9 ms |
| `road` | 9,051 | 102.2 ms | 67.0 ms | 40.9 ms | 14.7 ms |

An index helps little with a word like "road", which is in one tender out of five. `LIKE` finds 51 more there, such as "roadside", "broadcasting" and the town of Jagiroad.

With every tender copied 22 times (992,926 rows, PostgreSQL), `solar light` takes 819 ms with `LIKE` and 2.7 ms with the index.

`EXPLAIN (ANALYZE, COSTS OFF)` on PostgreSQL 17.12, shortened. With `LIKE` it reads every tender:

```
->  Seq Scan on tender t (actual time=0.261..30.424 rows=49 loops=1)
      Rows Removed by Filter: 45084
Execution Time: 30.978 ms
```

With the index it reads 50:

```
->  Bitmap Heap Scan on tender t (actual time=0.075..0.119 rows=49 loops=1)
      Recheck Cond: (search @@ '''solar'' & ''light'''::tsquery)
      Heap Blocks: exact=30
      ->  Bitmap Index Scan on tender_search (actual time=0.054..0.054 rows=50 loops=1)
Execution Time: 0.291 ms
```

`search "solar light" --explain` prints the full plan. SQLite has no `EXPLAIN ANALYZE`, so there it shows the query plan.

**My first version had the index and hardly used it.** Both databases still read every tender, because after a big load they had no statistics and didn't know that "solar" is rare. Three changes fixed it:

- `load` now ends with `ANALYZE`. `solar light` on PostgreSQL went from 25 ms to 1 ms.
- The index on `superseded_by` now holds only the replaced notices. With the full index SQLite chose it over the text index. That search went from 35 ms to under 1 ms.
- `load` also empties the waiting list where a GIN index keeps new rows. Right after a load, reading that list took 2.9 ms of a 3.2 ms search.

## Live notices

`python -m tender_etl ingest` reads the World Bank's [procurement notices API](https://datacatalog.worldbank.org/search/dataset/0037776/procurement-notice): invitations for bids in projects the bank finances in India. Buyers include state water departments, universities and municipal bodies. It needs no key and has no CAPTCHA, and the data is CC BY 4.0. The host has no robots.txt. If one appears, the client obeys it.

On 31 December 2026 it returned 7,723 notices in 18 seconds, and `closing` then showed 11 due in the next 14 days. The first four:

```
Closes            Days      Value  Tender      Department                        Title
2027-01-07 13:00     7  not given  OP00483086  Cyber Corporation Manipur Lim...  Setting up of State Data Centre 2.0 (SDC 2.0)
2027-01-08 00:00     8  not given  OP00487871  SPMU, WBADMIP                     Excavation of Shushunigeria 96 WDS, Shushunigeria...
2027-01-08 11:00     8  not given  OP00486179  Punjab Water Resources Division   Repair and rehabilitation of various buildings of...
2027-01-08 14:00     8  not given  OP00487834  DPMU - Bankura                    Excavation of Garpahar 220 WDS, Garpahar 248 WDS,...
```

What the client does:

- **Rate limit:** one request a second at most, or slower if robots.txt asks for it.
- **Retries:** up to four, on 429, 500, 502, 503, 504 and dropped connections. The wait doubles each time, with a random part. If the server sends `Retry-After`, it waits that long, and stops if that is over a minute.
- **Checkpoint:** written after every page. I stopped a run at row 2,000 and the next one continued from there. A checkpoint older than 24 hours is not used, because the list has moved on.
- **Raw answers:** saved byte for byte with a SHA-256 before anything is parsed, in `data/raw/worldbank/`.
- **Contacts:** names, phone numbers and emails of officials are in the API, but they are never requested.

**The API's default order loses rows.** Notices of the same day change places between two requests, so my first full read had 7,723 rows but 7,721 different notices. Two came twice and two never came. Sorting by id fixed it, and `ingest` now says so if any are still missing.

610 of the 7,723 are rejected, 496 of them because old notices have no closing date. The live source has its own report, `reports/data_quality_live.md`, because its numbers change every day.

## What I found in the archives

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
| `tender_search` | SQLite only: the full text index. In PostgreSQL it is a column of `tender` |
| `tender_version` | version of a tender ever loaded |
| `buyer`, `supplier`, `award` | office, company, award |
| `issue` | problem found in a source row, with the reason |

A load is one transaction, so a crash leaves the database as it was. The index on `closing_at` took the closing query from 6.5 ms to 0.5 ms on PostgreSQL 17 (`EXPLAIN ANALYZE`, one run each).

## Limits

- The two archives are historical. Himachal Pradesh covers 2012 to 2020 and Assam 2016 to 2022, and neither is updated any more.
- The live source covers only World Bank projects, not every tender in India. I left out GeM, which closed the connection to a script, and etenders.gov.in, which uses a CAPTCHA.
- Live notices have no estimated value and no awards here. Some give 00:00 as the closing time, which usually means no time was entered.
- Search covers titles and descriptions. The BoQ files are not in any of the three sources.
- One person's name can be several people, so a repeat winner with a person's name may be more than one.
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

The database tests run twice, on SQLite and on PostgreSQL. The PostgreSQL half is skipped unless `TENDER_TEST_PG_URL` is set. It works in a temporary schema and removes it afterwards. The README check needs the real files, so run `fetch` first. The download tests use a small local server that fails on purpose, so they need no internet.

The rows in `tests/fixtures` are real records cut down to the fields used here, with supplier names replaced.

## Data credits

- **Himachal Pradesh:** CivicDataLab, [Open Contracting Data Registry](https://data.open-contracting.org/en/publication/77), CC BY 4.0.
- **Assam:** Finance Department, Government of Assam, with CivicDataLab, from [data.gov.in](https://data.gov.in/catalog/assam-public-procurement-data) through the [Open Contracting Data Registry](https://data.open-contracting.org/en/publication/131), Government Open Data License - India.
- **Live notices:** The World Bank, [Procurement Notice](https://datacatalog.worldbank.org/search/dataset/0037776/procurement-notice), CC BY 4.0.

I changed the data as described above. The publishers don't endorse this project.
