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


@pytest.mark.parametrize("revision", ["", "a" * 40])
def test_empty_xml_error_retries_the_same_public_records_revision(monkeypatch, revision):
    # Reproduce the parser error seen on two scheduled reads.
    bad = feedparser.parse(b'\n\n<?xml version="1.0"?><error>Temporary outage</error>')
    assert bad.bozo and not bad.entries
    monkeypatch.setenv("PUBLIC_RECORDS_COMMIT", revision)
    expected = parser.PUBLIC_RECORDS.replace("/main/", f"/{revision}/") if revision else parser.PUBLIC_RECORDS
    recovered = response(entries=[{"title": "Public notice"}], status=200)
    fetch = Mock(side_effect=[bad, recovered])
    monkeypatch.setattr(parser.feedparser, "parse", fetch)
    sleep = Mock()
    monkeypatch.setattr(parser.time, "sleep", sleep)
    assert parser.parse_feed(parser.PUBLIC_RECORDS) is recovered
    assert fetch.call_args_list == [call(expected), call(expected)]
    sleep.assert_called_once_with(2)


@pytest.mark.parametrize("status, attempts", [(403, 1), (404, 1), (429, 1), (502, 2), (503, 2), (504, 2)])
def test_http_error_body_never_reaches_public_records_publisher(reads, status, attempts):
    fetch, sleep = reads
    fetch.return_value = response(status=status, entries=[{"title": "Error document"}])
    assert parser.parse_feed(parser.PUBLIC_RECORDS) is None
    assert fetch.call_count == attempts
    assert sleep.call_count == attempts - 1


def test_plain_text_mime_warning_with_valid_public_records_is_read_once(reads):
    fetch, sleep = reads
    feed = response(ValueError("text/plain is not an XML media type"),
                    entries=[{"title": "Notice"}], status=200)
    fetch.return_value = feed
    assert parser.parse_feed(parser.PUBLIC_RECORDS) is feed
    fetch.assert_called_once()
    sleep.assert_not_called()


def test_partial_xml_is_not_published_after_two_bad_reads(monkeypatch):
    broken = feedparser.parse(b'<rss><channel><item><title>Partial</title></item>')
    assert broken.bozo and broken.entries
    fetch = Mock(return_value=broken)
    monkeypatch.setattr(parser.feedparser, "parse", fetch)
    monkeypatch.setattr(parser.time, "sleep", Mock())
    assert parser.parse_feed(parser.PUBLIC_RECORDS) is None
    assert fetch.call_count == 2
