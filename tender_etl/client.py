"""A small, polite HTTP client.

It obeys robots.txt, leaves a gap between requests, tries temporary errors again with growing waits, and
waits as long as the server asks. Errors that will not go away, such as a 404, stop it at once.
"""
import http.client
import random
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

from .sources import FetchError

USER_AGENT = "tender-etl"
TEMPORARY = {429, 500, 502, 503, 504}


class Client:
    def __init__(self, min_interval=1.0, retries=4, backoff=1.0, jitter=0.5, max_wait=60.0, timeout=30.0,
                 sleep=time.sleep, clock=time.monotonic):
        self.min_interval, self.retries, self.backoff = min_interval, retries, backoff
        self.jitter, self.max_wait, self.timeout = jitter, max_wait, timeout
        self.sleep, self.clock = sleep, clock
        self._robots = {}       # host -> rules
        self._last_start = {}   # host -> when the last request began

    def get(self, url):
        rules = self._rules(url)
        if not rules.can_fetch(USER_AGENT, url):
            raise FetchError(f"robots.txt does not allow {url}")
        return self._request(url, max(self.min_interval, float(rules.crawl_delay(USER_AGENT) or 0)))

    def _rules(self, url):
        """No robots.txt means everything is allowed. One that is refused or broken means nothing is."""
        parts = urlsplit(url)
        if parts.netloc not in self._robots:
            rules = RobotFileParser()
            try:
                rules.parse(self._request(f"{parts.scheme}://{parts.netloc}/robots.txt", 0).decode("utf-8", "replace").splitlines())
            except FetchError as error:
                if getattr(error, "status", None) not in (404, 410):
                    raise FetchError(f"Could not read robots.txt, so nothing was downloaded. {error}") from error
                rules.parse([])
            self._robots[parts.netloc] = rules
        return self._robots[parts.netloc]

    def _request(self, url, interval):
        host = urlsplit(url).netloc
        for attempt in range(self.retries + 1):
            wait = self._last_start.get(host, float("-inf")) + interval - self.clock()
            if wait > 0:
                self.sleep(wait)
            self._last_start[host] = self.clock()
            asked_wait = None
            try:
                request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    return response.read()
            except urllib.error.HTTPError as error:
                problem = f"the server answered {error.code}"
                if error.code not in TEMPORARY:
                    failed = FetchError(f"{url}: {problem}")
                    failed.status = error.code
                    raise failed from error
                asked_wait = _seconds(error.headers.get("Retry-After"))
            except (OSError, http.client.HTTPException) as error:   # no connection, a timeout or a cut-off answer
                problem = str(error) or type(error).__name__
            if asked_wait and asked_wait > self.max_wait:
                raise FetchError(f"{url}: the server asks to wait {asked_wait:.0f} seconds. Run it again after that.")
            if attempt < self.retries:
                self.sleep(asked_wait or self.backoff * 2 ** attempt + random.uniform(0, self.jitter))
        raise FetchError(f"Gave up on {url} after {self.retries + 1} tries: {problem}")


def _seconds(retry_after):
    try:
        return float(retry_after)
    except (TypeError, ValueError):   # missing, or a date, which the normal growing wait covers
        return None
