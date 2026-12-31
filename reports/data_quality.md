# Data quality report

Every row counted here is listed with its id and reason in `data_quality_rows.csv`.

| Source | Rows | Loaded | Rejected |
|---|---:|---:|---:|
| Assam | 34,232 | 34,229 | 3 |
| Himachal Pradesh | 3,791 | 3,791 | 0 |

## Rejected: not loaded

| Reason | Assam | Himachal Pradesh | What it means | Example |
|---|---:|---:|---|---|
| `closes_before_published` | 1 | 0 | The tender closes before it was published, so one date is wrong. | 2021_BoTC_20855_12 (published 2022-02-02 12:45:00, bid opening 08-02-2021 15:00) |
| `test_tender` | 2 | 0 | The title says it is a test tender. | 2019_CFMS_12796_1 (Test Tender for Online Payment Process 30Apr2019) |

## Repaired: loaded after a fix

| Reason | Assam | Himachal Pradesh | What it means | Example |
|---|---:|---:|---|---|
| `published_date_swapped` | 12,471 | 0 | The source swapped day and month in the published date. Swapped back. | 2016_APHC_1038_1 (2016-10-09 13:00:00 read as 10 Sep 2016) |

## Flagged: loaded, but check before use

| Reason | Assam | Himachal Pradesh | What it means | Example |
|---|---:|---:|---|---|
| `award_date_missing` | 0 | 20 | There is an award but no award date. | 2017_PWD_14798_10 |
| `award_value_placeholder` | 0 | 11 | An award is between Rs 1 and Rs 999. Stored as empty. | 2013_HPIPH_1554_1 (award 1: 123) |
| `award_value_zero` | 0 | 61 | An award has the value 0. Stored as empty. | 2014_HPIPH_4957_1 (award 1: 0; award 2: 0; award 3: 0; award 4: 0) |
| `same_day_repeat` | 512 | 4 | The same notice is listed twice on one day. Both are kept, a person should check. | 2016_DOT_1139_1 (same as 2016_DOT_1139_2) |
| `supplier_placeholder` | 0 | 37 | The supplier name is a filler such as "Govt. Contractor". Stored as empty. | 2013_HPIPH_2537_1 (award 1: individual) |
| `value_missing` | 1,580 | 2 | No estimated value. Stored as empty. | 2019_CD_14914_1 |
| `value_placeholder` | 16 | 4 | The estimated value is between Rs 1 and Rs 999. Stored as empty. | 2017_ICD_1931_1 (1) |
| `value_very_large` | 17 | 0 | The estimated value is Rs 500 crore or more. Kept, but check it by hand. | 2017_FCS_1598_1 (19803960000) |
| `value_zero` | 2,410 | 35 | The estimated value is 0. Stored as empty, so averages stay right. | 2016_AP_1305_1 (0) |
