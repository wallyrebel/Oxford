from bs4 import BeautifulSoup
from unittest.mock import Mock
import pytest
import requests
from rss_to_wp.cli import process_feed
from rss_to_wp.config import FeedConfig
from rss_to_wp.feeds import parser
from rss_to_wp.feeds.filter import parse_entry_date
from rss_to_wp.images.downloader import stock_query
from rss_to_wp.rewriter.quality import EditorialSkipError, validate_draft
from rss_to_wp.storage import DedupeStore
from rss_to_wp.university import SYNDICATOR, UM_AUTHOR
from rss_to_wp.wordpress.client import WordPressClient


@pytest.mark.parametrize("failure", [requests.ReadTimeout(), requests.ConnectionError(
    "Connection aborted.", ConnectionResetError(104, "Connection reset by peer"))])
def test_university_read_recovers_from_transient_failure(monkeypatch, failure):
    response = Mock(status_code=200)
    fetch = Mock(side_effect=[failure, response])
    monkeypatch.setattr(parser.requests, "get", fetch)
    monkeypatch.setattr(parser.time, "sleep", Mock())
    url = UM_AUTHOR + "feed/"
    assert parser.university_response(url) is response
    assert fetch.call_count == 2
    assert all(c.args == (url,) and not c.kwargs["allow_redirects"] for c in fetch.call_args_list)


@pytest.mark.parametrize("failure, attempts", [
    (requests.ConnectionError, 2), (requests.exceptions.SSLError, 1), (requests.exceptions.ProxyError, 1)
])
def test_university_connection_errors_are_bounded(monkeypatch, failure, attempts):
    fetch = Mock(side_effect=failure("unavailable"))
    monkeypatch.setattr(parser.requests, "get", fetch)
    monkeypatch.setattr(parser.time, "sleep", Mock())
    with pytest.raises(failure):
        parser.university_response(UM_AUTHOR + "feed/")
    assert fetch.call_count == attempts


@pytest.mark.parametrize("status, attempts", [(403, 1), (404, 1), (429, 1), (502, 2), (503, 2), (504, 2)])
def test_university_read_surfaces_persistent_error(monkeypatch, status, attempts):
    response = Mock(status_code=status)
    response.raise_for_status.side_effect = requests.HTTPError(response=response)
    fetch = Mock(return_value=response)
    monkeypatch.setattr(parser.requests, "get", fetch)
    monkeypatch.setattr(parser.time, "sleep", Mock())
    with pytest.raises(requests.HTTPError):
        parser.university_response(parser.UNIVERSITY_NEWS)
    assert fetch.call_count == attempts


def test_manual_public_records_revision_only_changes_that_feed_fetch(monkeypatch):
    revision = "a" * 40
    fetch = Mock(return_value=parser.feedparser.FeedParserDict(bozo=False, entries=[]))
    monkeypatch.setattr(parser.feedparser, "parse", fetch)
    monkeypatch.setenv("PUBLIC_RECORDS_COMMIT", revision)
    parser.parse_feed(parser.PUBLIC_RECORDS)
    fetch.assert_called_with(parser.PUBLIC_RECORDS.replace("/main/", f"/{revision}/"))
    parser.parse_feed("https://example.org/news.xml")
    fetch.assert_called_with("https://example.org/news.xml")
    monkeypatch.setenv("PUBLIC_RECORDS_COMMIT", "other/branch")
    assert parser.parse_feed(parser.PUBLIC_RECORDS) is None
    assert fetch.call_count == 2
    monkeypatch.delenv("PUBLIC_RECORDS_COMMIT")
    parser.parse_feed(parser.PUBLIC_RECORDS)
    fetch.assert_called_with(parser.PUBLIC_RECORDS)


def test_blood_service_preserves_rss_publication_date(monkeypatch):
    class Response:
        status_code = 200
        content = b"""<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel>
        <item><title>Holiday hours</title><link>https://msblood.com/holiday/</link>
        <pubDate>Sun, 22 Nov 2026 12:00:06 +0000</pubDate>
        <content:encoded><![CDATA[<p>Flowood Donor Center, Flowood, MS</p><ul><li>Wednesday, November 25: 7:30 AM</li></ul>
        <p>Oxford Donor Center<br>2627 West Oxford Loop, Suite C, Oxford, MS</p>
        <ul><li>Wednesday, November 25: 9 AM to 2:30 PM</li></ul><h3>Giveaway</h3>]]></content:encoded></item></channel></rss>"""

        def raise_for_status(self):
            pass

    monkeypatch.setattr(parser.requests, "get", lambda *args, **kwargs: Response())
    entry, = parser.parse_feed(parser.BLOOD_NEWS).entries
    assert parse_entry_date(entry).isoformat() == "2026-11-22T12:00:06+00:00"
    assert "9 AM to 2:30 PM" in entry.summary and "Flowood" not in entry.summary and "Giveaway" not in entry.summary


def donor_feed(monkeypatch, body):
    xml = f"""<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel>
        <item><title>Hours</title><link>https://msblood.com/holiday/</link>
        <pubDate>Sat, 12 Dec 2026 12:00:00 GMT</pubDate>
        <content:encoded><![CDATA[{body}]]></content:encoded></item></channel></rss>"""
    monkeypatch.setattr(parser.requests, "get", Mock(return_value=Mock(status_code=200, content=xml.encode())))


def test_shifted_donor_hours_are_not_necessarily_longer():
    source = "Oxford Donor Center hours on December 24 are 7:30 AM–3:30 PM."
    draft = dict(headline="Oxford donor center lists extended hours", paragraphs=[source], excerpt=source)
    with pytest.raises(EditorialSkipError, match="duration"):
        validate_draft(draft, source)
    draft["headline"] = "Oxford donor center announces holiday hours"
    assert validate_draft(draft, source)["headline"] == draft["headline"]


def test_oxford_center_section_keeps_only_its_dated_hours(monkeypatch):
    donor_feed(monkeypatch, """
        <h2>Flowood Donor Center</h2><p>115 Tree Street, Flowood, MS</p>
        <h3>Holiday Hours of Operation</h3><ul><li>December 27 | 10 AM–3:30 PM</li></ul>
        <h2>Oxford Donor Center</h2><p><strong>2627 West Oxford Loop, Suite C, Oxford, MS 38655</strong></p>
        <h3>Holiday Hours of Operation</h3><ul>
        <li><strong>December 21–23</strong> | 9 AM–5 PM</li>
        <li>December 24 | 7:30 AM–3:30 PM</li><li>December 25 | CLOSED</li>
        <li>December 27–28 | CLOSED</li><li>January 1 | 10 AM–3:30 PM</li></ul>
        <h2>Other sites</h2><ul><li>January 2 | 7 AM–4 PM</li></ul>""")
    entry, = parser.parse_feed(parser.BLOOD_NEWS).entries
    assert entry.summary.splitlines()[1:] == [
        "Oxford Donor Center", "2627 West Oxford Loop, Suite C, Oxford, MS 38655",
        "December 21–23 | 9 AM–5 PM", "December 24 | 7:30 AM–3:30 PM",
        "December 25 | CLOSED", "December 27–28 | CLOSED", "January 1 | 10 AM–3:30 PM",
    ]
    assert parse_entry_date(entry).date().isoformat() == "2026-12-12"


@pytest.mark.parametrize("change", [
    "<p>Flowood, MS</p>", "<h2>Flowood Donor Center</h2><p>Oxford, MS</p>",
    "<p>Oxford, MS</p><h2>Oxford Donor Center</h2><p>Oxford, MS</p>",
])
def test_oxford_rejects_mixed_locations(monkeypatch, change):
    donor_feed(monkeypatch, f"<h2>Oxford Donor Center</h2>{change}<h3>Holiday Hours of Operation</h3>"
                            "<ul><li>December 25 | CLOSED</li></ul>")
    assert parser.parse_feed(parser.BLOOD_NEWS) is None


def test_oxford_never_silently_drops_a_bad_hours_row(monkeypatch):
    donor_feed(monkeypatch, "<h2>Oxford Donor Center</h2><p>Oxford, MS</p><h3>Hours of Operation</h3>"
                            "<ul><li>December 25 | CLOSED</li><li>December 26 | 9 AM–</li></ul>")
    assert parser.parse_feed(parser.BLOOD_NEWS) is None


@pytest.mark.parametrize("dash", ["–", "—", "-", " through "])
def test_oxford_hours_include_the_complete_range_and_closures(monkeypatch, dash):
    donor_feed(monkeypatch, f"""<p>OXFORD DONOR CENTER<br>2627 West Oxford Loop, Suite C, Oxford, MS 38655</p>
        <ul><li>Tuesday{dash}Friday, December 15–18: 9:00 AM–5:00 PM</li>
        <li>Saturday, December 19: CLOSED</li></ul><p>Flowood, MS</p><ul><li>Tuesday, December 15: 7 AM</li></ul>""")
    entry, = parser.parse_feed(parser.BLOOD_NEWS).entries
    assert "Suite C" in entry.summary and "9:00 AM–5:00 PM" in entry.summary
    assert "CLOSED" in entry.summary and "Flowood" not in entry.summary and "7 AM" not in entry.summary
    assert parse_entry_date(entry).isoformat() == "2026-12-12T12:00:00+00:00"


@pytest.mark.parametrize("body,errors", [
    ("<p>Flowood Donor Center, Flowood, MS</p>", 0),
    ("<p>Oxford Donor Center, Oxford, MS</p><ul><li>Unrecognized schedule</li></ul>", 1),
    ("", 1),
])
def test_filtered_feed_is_distinct_from_failed_feed(monkeypatch, body, errors):
    donor_feed(monkeypatch, body)
    feed = FeedConfig(name="MBS", url=parser.BLOOD_NEWS)
    assert process_feed(feed, Mock(), Mock(), Mock(), None, True, 48, Mock()) == (0, 0, errors)


def author_feed(monkeypatch, *, author="University of Mississippi", path=SYNDICATOR,
                author_url=UM_AUTHOR, published="2026-12-14T19:00:00+00:00", canonical=None, fresh=True):
    url = path + "um-research/"
    rss = f"""<rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/"><channel>
        <item><title>UM research</title><link>{url}</link>
        <dc:creator>{author}</dc:creator><pubDate>Mon, 14 Dec 2026 19:00:00 GMT</pubDate>
        <description>Partial teaser</description></item></channel></rss>"""
    page = BeautifulSoup(f"""<link rel="canonical" href="{canonical or url}">
        <meta property="article:published_time" content="{published}">
        <article><header class="entry-header"><h1>UM research</h1>
        <div class="byline"><a href="{author_url}">University of Mississippi</a></div></header>
        <div class="entry-content"><h2 class="wp-block-heading">Science in schools</h2>
        <h3 class="wp-block-heading">by A. Reporter</h3><p class="wp-block-paragraph">A <b>biology</b> lesson.</p>
        <ul class="wp-block-list"><li>First instructor</li><li>Second instructor</li></ul>
        <nav><ul class="wp-block-list"><li>Other articles</li></ul></nav>
        <figure><img src="other.jpg"><figcaption>A caption.</figcaption></figure><aside>Read more</aside>
        </div></article><article><header class="entry-header"><div class="byline">
        <a href="{UM_AUTHOR}">University of Mississippi</a></div></header>
        <div class="entry-content"><p class="wp-block-paragraph">Unrelated item</p></div></article>""", "html.parser")
    blocked = requests.HTTPError(response=Mock(status_code=403))
    get_page = Mock(side_effect=[blocked, page])
    monkeypatch.setattr(parser, "university_page", get_page)
    monkeypatch.setattr(parser, "is_within_window", lambda stamp, hours: fresh)
    monkeypatch.setattr(parser.requests, "get", Mock(return_value=Mock(status_code=200, content=rss.encode())))
    return get_page


def test_university_403_uses_verified_full_release(monkeypatch):
    author_feed(monkeypatch)
    entry, = parser.parse_feed(parser.UNIVERSITY_NEWS).entries
    assert entry.summary.split("\n\n") == [
        "Byline: University of Mississippi", "Science in schools", "by A. Reporter",
        "A biology lesson.", "First instructor", "Second instructor",
    ]
    assert entry.link == SYNDICATOR + "um-research/"
    assert parse_entry_date(entry).isoformat() == "2026-12-14T19:00:00+00:00"


@pytest.mark.parametrize("changes", [
    {"author": "Staff"}, {"path": "https://example.org/"}, {"author_url": SYNDICATOR},
    {"published": "2026-12-15T19:00:00+00:00"}, {"canonical": SYNDICATOR + "unrelated/"},
])
def test_university_backup_rejects_unverified_pages(monkeypatch, changes):
    get_page = author_feed(monkeypatch, **changes)
    assert parser.parse_feed(parser.UNIVERSITY_NEWS) is None
    if "path" in changes or "author" in changes:
        assert get_page.call_count == 1


def test_old_university_releases_are_not_downloaded(monkeypatch):
    get_page = author_feed(monkeypatch, fresh=False)
    assert parser.parse_feed(parser.UNIVERSITY_NEWS).entries == []
    assert get_page.call_count == 1


def test_campus_images_use_the_approved_subject():
    feed = "University of Mississippi News"
    assert stock_query("Major gift", feed, "A new catering kitchen") == "catering kitchen"
    assert stock_query("Top finish", feed, "Student futures trading team") == "financial trading chart"
    assert stock_query("Model frogs in classrooms", feed) == "frog"
    assert stock_query("Oxford hours", "Mississippi Blood Services Oxford notices") == "blood donation"


@pytest.mark.parametrize("reverse", [False, True])
def test_source_change_does_not_republish_an_existing_release(tmp_path, reverse):
    prior = parser.UNIVERSITY_NEWS + "2026/12/business-team-us-finish/index.html"
    current = SYNDICATOR + "business-team-u-s-finish"
    if reverse:
        prior, current = current, prior
    store = DedupeStore(tmp_path / "state.db")
    store.mark_processed("abc", parser.UNIVERSITY_NEWS, "Business team", prior)
    assert store.is_source_processed(current)
    assert not store.is_source_processed(SYNDICATOR + "another-story")
    wp = WordPressClient("https://example.com", "editor", "password")
    wp.session = Mock()
    wp.session.get.return_value.json.return_value = [{"content": {"rendered": f'<a href="{prior}">Source</a>'}}]
    assert wp.check_duplicate_by_source_url(current)
    assert wp.session.get.call_args.kwargs["params"]["search"] in prior
    assert not wp.check_duplicate_by_source_url("https://example.com/business-team-us-finish")


def test_newsroom_uses_live_feed_entry_point_and_only_release_text(monkeypatch):
    url = parser.UNIVERSITY_NEWS + "2026/11/food-drive/index.html"
    listing = f'<main><a href="{url}">Release</a><a href="https://example.org/">Outside</a></main>'
    release = """<main><h1>Food drive</h1><h2 class="small-text">Published</h2>
    <div>November 15, 2026</div><section class="news-content"><div class="wysiwyg">
    <p>Volunteers distributed food.</p><figure>Image caption</figure></div></section></main>"""
    pages = {parser.UNIVERSITY_NEWS: listing, url: release}
    monkeypatch.setattr(parser, "university_page", lambda target: BeautifulSoup(pages[target], "html.parser"))
    feed = parser.parse_feed(parser.UNIVERSITY_NEWS)
    assert [e.link for e in feed.entries] == [url]
    assert parser.get_entry_content(feed.entries[0]) == "Volunteers distributed food."
    assert parse_entry_date(feed.entries[0]).date().isoformat() == "2026-11-15"


@pytest.mark.parametrize("status", [404, 410, 503])
def test_newsroom_keeps_available_releases_when_a_listed_story_is_gone(monkeypatch, status):
    missing = parser.UNIVERSITY_NEWS + "2026/11/removed/index.html"
    available = parser.UNIVERSITY_NEWS + "2026/11/campus-concert/index.html"
    links = [missing, available]

    def page(url):
        if url == parser.UNIVERSITY_NEWS:
            anchors = "".join(f'<a href="{link}">News</a>' for link in links)
            return BeautifulSoup(f"<main>{anchors}</main>", "html.parser")
        if url == missing:
            response = requests.Response()
            response.url, response.status_code = url, status
            response.raise_for_status()
        return BeautifulSoup('<main><h1>Campus concert</h1><h2 class="small-text">Published</h2>'
                             '<div>November 30, 2026</div><section class="news-content">'
                             '<div class="wysiwyg"><p>The concert opens Friday.</p></div></section></main>', "html.parser")

    monkeypatch.setattr(parser, "university_page", page)
    if status == 503:
        assert parser.parse_feed(parser.UNIVERSITY_NEWS) is None
    else:
        assert [entry.link for entry in parser.university_news().entries] == [available]
        links.remove(available)
        assert parser.parse_feed(parser.UNIVERSITY_NEWS) is None
