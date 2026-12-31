import gzip
import json
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import pytest

from tender_etl import live
from tender_etl.client import Client
from tender_etl.sources import FetchError

NOW = datetime(2026, 12, 31, 11, 0, tzinfo=timezone.utc)


@pytest.fixture
def api(web):
    """A stand-in for the notices API: seven notices, newest first, with the same paging."""
    web.notices = [{"id": f"OP{n}", "bid_description": f"Work {n}"} for n in range(7, 0, -1)]
    web.broken_from = None
    web.cap = 1000
    web.on_page = lambda start: None

    def answer(path):
        query = {k: v[0] for k, v in parse_qs(urlsplit(path).query).items()}
        start, rows = int(query["os"]), min(int(query["rows"]), web.cap)
        if web.broken_from is not None and start >= web.broken_from:
            return 503, {}, b""
        web.on_page(start)
        notices = web.notices
        if query.get("srt") != "id" and start:   # like the real API, notices of one day change places between requests
            notices = notices[1:] + notices[:1]
        page = {"rows": rows, "os": query["os"], "total": str(len(notices)), "procnotices": notices[start:start + rows]}
        return 200, {}, json.dumps(page).encode()

    web.answer = answer
    web.offsets = lambda: [int(parse_qs(urlsplit(p).query)["os"][0]) for p in web.asked()]
    return web


@pytest.fixture
def run(api, tmp_path, clock):
    def go(now=NOW, **options):
        client = Client(min_interval=0, retries=1, jitter=0, sleep=clock.sleep, clock=clock.time)
        return live.ingest(tmp_path, client, api=api.url + "/notices", now=now, log=lambda line: None, **({"page_size": 2} | options))
    return go


def saved(tmp_path):
    return [json.loads(line) for line in gzip.open(tmp_path / "worldbank.jsonl.gz", "rt", encoding="utf-8")]


def test_every_page_is_downloaded_and_put_in_one_file(run, api, tmp_path):
    result = run()
    assert (result.pages, result.rows, result.total, result.resumed) == (4, 7, 7, False)
    assert api.offsets() == [0, 2, 4, 6]
    rows = saved(tmp_path)
    assert [r["id"] for r in rows] == ["OP7", "OP6", "OP5", "OP4", "OP3", "OP2", "OP1"]
    assert rows[0]["fetched_at"] == "2026-12-31T11:00:00+00:00"
    entry = json.loads((tmp_path / "manifest.json").read_text())["worldbank"]
    assert entry["rows"] == 7 and entry["url"].startswith(api.url)


def test_the_raw_answers_are_kept_byte_for_byte(run, api, tmp_path):
    result = run()
    pages = sorted(result.folder.glob("page-*.json.gz"))
    assert [p.name for p in pages] == ["page-000000.json.gz", "page-000002.json.gz", "page-000004.json.gz", "page-000006.json.gz"]
    assert gzip.decompress(pages[3].read_bytes()) == api.answer("/notices?os=6&rows=2&srt=id")[2]


def test_a_notice_without_an_id_is_still_passed_on(run, api, tmp_path):
    api.notices += [{"bid_description": "No id"}, {"bid_description": "No id either"}]
    run()
    assert len(saved(tmp_path)) == 9   # the load step rejects it and says why


def test_personal_contact_details_are_never_asked_for(run, api):
    run()
    fields = parse_qs(urlsplit(api.asked()[0]).query)["fl"][0].split(",")
    assert "contact_organization" in fields
    assert not {"contact_name", "contact_email", "contact_phone_no", "contact_address", "notice_text"} & set(fields)


def test_a_stopped_run_continues_where_it_stopped(run, api, tmp_path):
    run()
    good = (tmp_path / "worldbank.jsonl.gz").read_bytes()
    api.paths.clear()
    api.broken_from = 4
    api.notices.insert(0, {"id": "OP8", "bid_description": "Work 8"})
    with pytest.raises(FetchError, match="503"):
        run(now=NOW + timedelta(hours=1))
    assert (tmp_path / "worldbank.jsonl.gz").read_bytes() == good

    api.paths.clear()
    api.broken_from = None
    result = run(now=NOW + timedelta(hours=2))
    assert result.resumed is True
    assert api.offsets() == [4, 6]
    assert [r["id"] for r in saved(tmp_path)] == ["OP8", "OP7", "OP6", "OP5", "OP4", "OP3", "OP2", "OP1"]


def test_an_old_checkpoint_is_not_continued(run, api):
    api.broken_from = 4
    with pytest.raises(FetchError):
        run()
    api.broken_from = None
    api.paths.clear()
    assert run(now=NOW + timedelta(days=2)).resumed is False
    assert api.offsets() == [0, 2, 4, 6]


def test_a_checkpoint_for_other_settings_is_not_continued(run, api):
    api.broken_from = 4
    with pytest.raises(FetchError):
        run()
    api.broken_from = None
    assert run(page_size=3).resumed is False


def test_a_damaged_page_on_disk_means_starting_again(run, api, tmp_path):
    api.broken_from = 4
    with pytest.raises(FetchError):
        run()
    next(tmp_path.glob("raw/worldbank/*/page-000002.json.gz")).write_bytes(b"cut off")
    api.broken_from = None
    api.paths.clear()
    assert run().resumed is False
    assert api.offsets() == [0, 2, 4, 6]


def test_a_finished_run_is_followed_by_a_new_one(run, api):
    first = run()
    second = run(now=NOW + timedelta(minutes=5))
    assert second.resumed is False
    assert first.folder != second.folder and first.folder.exists()


def test_only_the_newest_pages(run, api, tmp_path):
    result = run(max_pages=2)
    assert (result.pages, result.rows, result.total) == (2, 4, 7)
    assert [r["id"] for r in saved(tmp_path)] == ["OP7", "OP6", "OP5", "OP4"]


def test_a_server_that_sends_smaller_pages_loses_nothing(run, api, tmp_path):
    api.cap = 3
    run(page_size=5)
    assert api.offsets() == [0, 3, 6]
    assert len(saved(tmp_path)) == 7


@pytest.mark.parametrize("body, problem", [
    (b"<html>maintenance</html>", "not the expected JSON"),
    (b'{"total": "7"}', "not the expected JSON"),
    (b'{"total": "7", "procnotices": []}', "empty page at row 0 of 7"),
])
def test_a_wrong_answer_is_an_error_and_is_not_kept(run, api, tmp_path, body, problem):
    api.answer = lambda path: (200, {}, body)
    with pytest.raises(FetchError, match=problem):
        run()
    assert not list(tmp_path.glob("raw/worldbank/*/page-*"))
    assert not (tmp_path / "worldbank.jsonl.gz").exists()


def test_a_notice_published_during_the_run_is_not_saved_twice(run, api, tmp_path):
    api.on_page = lambda start: start == 2 and api.notices.insert(0, {"id": "OP8", "bid_description": "Work 8"})
    result = run()
    assert [r["id"] for r in saved(tmp_path)] == ["OP7", "OP6", "OP5", "OP4", "OP3", "OP2", "OP1"]
    assert (result.rows, result.unseen) == (7, 1)   # OP8 was added above the rows already read


def test_a_notice_lost_during_the_run_is_reported(run, api, tmp_path):
    api.on_page = lambda start: start == 2 and api.notices.pop(0)
    result = run()
    assert "OP5" not in [r["id"] for r in saved(tmp_path)]   # it moved up to a page that was already read
    assert result.unseen == 1


def test_nothing_is_unseen_after_a_quiet_run(run, api):
    assert run().unseen == 0
    assert run(max_pages=2, now=NOW + timedelta(minutes=1)).unseen == 0   # the rest was not asked for
