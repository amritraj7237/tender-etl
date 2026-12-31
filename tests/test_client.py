import pytest

from tender_etl.client import Client
from tender_etl.sources import FetchError


@pytest.fixture
def client(clock):
    return Client(min_interval=1.0, retries=3, backoff=1.0, jitter=0.0, sleep=clock.sleep, clock=clock.time)


def answers(*replies):
    """Give each reply once, then repeat the last one."""
    left = list(replies)
    return lambda path: left.pop(0) if len(left) > 1 else left[0]


def test_returns_the_body_and_says_who_is_asking(web, client):
    assert client.get(web.url + "/a") == b"ok"
    assert web.agent.startswith("tender-etl")


def test_waits_between_requests(web, client, clock):
    client.get(web.url + "/a")
    clock.sleeps.clear()
    client.get(web.url + "/b")
    assert clock.sleeps == [1.0]
    clock.now += 5
    client.get(web.url + "/c")
    assert clock.sleeps == [1.0]


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504])
def test_a_temporary_error_is_tried_again_with_longer_waits(web, client, clock, status):
    client.get(web.url + "/first")
    web.answer = answers((status, {}, b""), (status, {}, b""), (status, {}, b""), (200, {}, b"fine"))
    clock.now += 5
    clock.sleeps.clear()
    assert client.get(web.url + "/a") == b"fine"
    assert clock.sleeps == [1.0, 2.0, 4.0]


def test_gives_up_after_the_last_try(web, client):
    web.answer = answers((503, {}, b""))
    with pytest.raises(FetchError, match="after 4 tries.*503"):
        client.get(web.url + "/a")
    assert len(web.asked()) == 4


def test_a_missing_page_is_not_tried_again(web, client):
    web.answer = answers((404, {}, b""))
    with pytest.raises(FetchError, match="404"):
        client.get(web.url + "/a")
    assert len(web.asked()) == 1


def test_waits_as_long_as_the_server_asks(web, client, clock):
    web.answer = answers((429, {"Retry-After": "29"}, b""), (200, {}, b"fine"))
    assert client.get(web.url + "/a") == b"fine"
    assert 29.0 in clock.sleeps


def test_stops_when_the_server_asks_for_a_very_long_wait(web, client, clock):
    web.answer = answers((429, {"Retry-After": "7200"}, b""))
    with pytest.raises(FetchError, match="7200 seconds"):
        client.get(web.url + "/a")
    assert len(web.asked()) == 1
    assert max(clock.sleeps, default=0) < 60


def test_a_cut_off_answer_is_tried_again(web, client):
    web.answer = answers((200, {"Content-Length": "500"}, b"half"), (200, {}, b"whole"))
    assert client.get(web.url + "/a") == b"whole"


def test_a_server_that_is_down_is_a_clear_error(clock):
    client = Client(retries=1, jitter=0.0, timeout=0.3, sleep=clock.sleep, clock=clock.time)
    with pytest.raises(FetchError, match="robots.txt"):
        client.get("http://127.0.0.1:9/a")


def test_robots_txt_is_obeyed_and_read_once(web, client):
    web.robots = (200, {}, b"User-agent: *\nDisallow: /private/\n")
    client.get(web.url + "/open")
    with pytest.raises(FetchError, match="robots.txt does not allow"):
        client.get(web.url + "/private/x")
    assert web.paths == ["/robots.txt", "/open"]


@pytest.mark.parametrize("status", [401, 403, 500])
def test_a_refused_or_broken_robots_txt_means_no(web, client, status):
    web.robots = (status, {}, b"")
    with pytest.raises(FetchError, match="robots.txt"):
        client.get(web.url + "/a")
    assert web.asked() == []


def test_a_longer_crawl_delay_wins(web, client, clock):
    web.robots = (200, {}, b"User-agent: *\nCrawl-delay: 7\nDisallow: /x\n")
    client.get(web.url + "/a")
    clock.sleeps.clear()
    client.get(web.url + "/b")
    assert clock.sleeps == [7.0]
