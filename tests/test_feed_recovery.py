from unittest.mock import Mock, call
from urllib.error import URLError

import feedparser
import pytest

from rss_to_wp.feeds import parser


URL = "https://fetchrss.com/rss/example.xml"


def response(error=None, entries=(), status=None):
    return feedparser.FeedParserDict(
        entries=list(entries), feed={}, status=status,
        bozo=bool(error), bozo_exception=error,
    )


@pytest.fixture
def reads(monkeypatch):
    fetch, sleep = Mock(), Mock()
    monkeypatch.setattr(parser.feedparser, "parse", fetch)
    monkeypatch.setattr(parser.time, "sleep", sleep)
    return fetch, sleep


@pytest.mark.parametrize("error", [
    URLError(ConnectionRefusedError(111, "Connection refused")),
    URLError(ConnectionResetError()),
    URLError(TimeoutError()),
    TimeoutError(),
])
def test_retry_returns_recovered_entries_once(reads, error):
    fetch, sleep = reads
    recovered = response(entries=[{"title": "Library hours"}], status=200)
    fetch.side_effect = [response(error), recovered]
    assert parser.parse_feed(URL) is recovered
    assert fetch.call_args_list == [call(URL), call(URL)]
    sleep.assert_called_once_with(2)


def test_second_failure_remains_visible(reads):
    fetch, sleep = reads
    failure = response(URLError(ConnectionRefusedError()))
    fetch.return_value = failure
    assert parser.parse_feed(URL) is failure
    assert fetch.call_count == 2
    sleep.assert_called_once()


@pytest.mark.parametrize("url, result", [
    (URL, response()),
    (URL, response(ValueError("malformed XML"))),
    (URL, response(URLError("certificate error"))),
    (URL, response(URLError(TimeoutError()), entries=[{"title": "Notice"}])),
    (URL, response(URLError(TimeoutError()), status=429)),
    ("https://example.com/feed", response(URLError(ConnectionRefusedError()))),
])
def test_no_retry_for_other_feeds_or_nontransport_errors(reads, url, result):
    fetch, sleep = reads
    fetch.return_value = result
    assert parser.parse_feed(url) is result
    fetch.assert_called_once_with(url)
    sleep.assert_not_called()
