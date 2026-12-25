"""RSS feed parsing."""

from __future__ import annotations

from html import unescape
from typing import Any, Optional
import os
import time

import feedparser
import pendulum
import re
from urllib.error import URLError
from urllib.parse import urljoin, urlsplit
from xml.sax import SAXParseException

import requests
from bs4 import BeautifulSoup

from rss_to_wp.feeds.filter import is_within_window, parse_entry_date
from rss_to_wp.university import OFFICIAL_RELEASE, SYNDICATED_RELEASE, UM_AUTHOR, UM_BYLINE
from rss_to_wp.utils import get_logger

logger = get_logger("feeds.parser")

UNIVERSITY_NEWS = "https://olemiss.edu/news/"
BLOOD_NEWS = "https://msblood.com/feed/"
PUBLIC_RECORDS = "https://raw.githubusercontent.com/wallyrebel/MississippiNewsGroup/main/data/public-records/oxford.xml"
WEEKDAY = r"(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)"
HOURS_LINE = re.compile(
    rf"^{WEEKDAY}(?:\s*(?:[-–—]|through|to)\s*{WEEKDAY})?\s*,\s*"
    r"[A-Za-z.]+\s+\d{1,2}\b.*(?:\bclosed\b|\b\d{1,2}(?::\d{2})?\s*[ap]\.?m\.?)", re.I
)
MONTH = r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"
DAY = r"(?:0?[1-9]|[12]\d|3[01])"
CLOCK = r"(?:0?[1-9]|1[0-2])(?::[0-5]\d)?\s*[ap]\.?m\.?"
DATED_HOURS = re.compile(
    rf"{MONTH}\s+{DAY}(?:\s*[-–—]\s*{DAY})?(?:,\s*\d{{4}})?\s*\|\s*"
    rf"(?:closed|{CLOCK}\s*(?:[-–—]|to)\s*{CLOCK})", re.I
)


def oxford_hours(body):
    """Keep an address and hours together, without crossing into another center."""
    headings = [h for h in body.select("h2") if h.get_text(" ", strip=True).casefold() == "oxford donor center"]
    if headings:
        if len(headings) != 1:
            raise ValueError("Ambiguous Oxford donor center sections")
        section = headings[0].find_next_siblings(limit=3)
        if len(section) != 3:
            raise ValueError("Incomplete Oxford donor center section")
        address, label, schedule = section
        if (address.name != "p" or label.name != "h3"
                or not re.fullmatch(r"(?:Holiday )?Hours of Operation", label.get_text(" ", strip=True), re.I)
                or schedule.name not in {"ul", "ol"}
                or not re.search(r"\bOxford,\s*MS\b", address.get_text(" ", strip=True), re.I)):
            raise ValueError("Unrecognized Oxford donor center section")
        center = "Oxford Donor Center\n" + address.get_text(" ", strip=True)
        rows = [li.get_text(" ", strip=True) for li in schedule.find_all("li", recursive=False)]
        if not rows or not all(DATED_HOURS.fullmatch(row) for row in rows):
            raise ValueError("Unrecognized Oxford donor center hours")
        return center, rows

    center = next((p for p in body.select("p")
                   if re.match(r"Oxford\s+Donor\s+Center\b", p.get_text(" ", strip=True), re.I)
                   and re.search(r"Oxford,\s*MS\b", p.get_text(" ", strip=True), re.I)), None)
    schedule = center.find_next_sibling() if center else None
    if not schedule or schedule.name not in {"ul", "ol"}:
        return None  # A drop-off address alone is not a donation schedule.
    rows = [li.get_text(" ", strip=True) for li in schedule.find_all("li", recursive=False)]
    if not rows or not all(HOURS_LINE.match(row) for row in rows):
        raise ValueError("Unrecognized Oxford donor center hours")
    return center.get_text(" ", strip=True), rows


def oxford_blood_notices():
    response = requests.get(BLOOD_NEWS, timeout=(5, 15), allow_redirects=False,
                            headers={"User-Agent": "OxfordMSNews/1.0 (+https://oxfordmsnews.com/)",
                                     "Accept-Encoding": "gzip, deflate"})
    response.raise_for_status()
    feed = feedparser.parse(response.content)
    if response.status_code != 200 or not feed.version or feed.bozo or not feed.entries:
        raise ValueError("Mississippi Blood Services feed unavailable")
    entries = []
    malformed = 0
    for entry in feed.entries:
        link = urlsplit(entry.get("link", ""))
        content = (entry.get("content") or [{}])[0].get("value", "")
        if not content:
            raise ValueError("Missing Mississippi Blood Services notice text")
        body = BeautifulSoup(content, "html.parser")
        for tag in body.select("figure,img,script,style"):
            tag.decompose()
        try:
            location = oxford_hours(body)
            if not location:
                continue
            center, hours = location
            if link.scheme != "https" or link.netloc != "msblood.com" or not entry.get("published_parsed"):
                raise ValueError("Missing donor notice identity or publication date")
        except ValueError:
            malformed += 1
            logger.warning("blood_schedule_unrecognized", url=entry.get("link"))
            continue
        context = [p.get_text(" ", strip=True) for p in body.select("p")
                   if re.search(r"critically needed|must collect approximately", p.get_text(" ", strip=True), re.I)]
        text = "\n".join([center, *hours, *context])
        title = "Oxford donor center schedule: " + entry.title
        if DATED_HOURS.fullmatch(hours[0]):
            # The source headline can promote incentives for several locations.
            title = "Oxford donor center hours and closures"
            text = f"Mississippi Blood Services notice published {entry.published}\n{text}"
        entries.append(feedparser.FeedParserDict(title=title, link=entry.link,
                       id=entry.link, published=entry.published,
                       published_parsed=entry.published_parsed, summary=text))
    if malformed and not entries:
        raise ValueError("No recognized Oxford donor schedule in the supplied lists")
    return feedparser.FeedParserDict(bozo=False, filtered=True, entries=entries, feed={"title":"Mississippi Blood Services"})


def university_response(url):
    """Retry a stalled newsroom or syndication read once, never an editorial failure."""
    for attempt in range(2):
        try:
            response = requests.get(url, timeout=(5, 15), allow_redirects=False,
                                    headers={"User-Agent": "OxfordMSNews/1.0 (+https://oxfordmsnews.com/)"})
            response.raise_for_status()
            return response
        except (requests.exceptions.SSLError, requests.exceptions.ProxyError):
            raise
        except (requests.Timeout, requests.ConnectionError):
            if attempt:
                raise
        except requests.HTTPError as exc:
            if attempt or exc.response is None or exc.response.status_code not in (502, 503, 504):
                raise
        logger.warning("university_read_retry", url=url)
        time.sleep(1)


def university_page(url):
    response = university_response(url)
    if response.status_code != 200:
        raise ValueError("University newsroom did not return the requested page")
    return BeautifulSoup(response.content, "html.parser")


def university_news():
    listing = university_page(UNIVERSITY_NEWS)
    urls = dict.fromkeys(urljoin(UNIVERSITY_NEWS, a["href"]) for a in listing.select("main a[href]"))
    releases = [u for u in urls if OFFICIAL_RELEASE.fullmatch(u)]
    if not releases:
        raise ValueError("University newsroom listing has no release links")
    entries = []
    for url in releases[:6]:
        try:
            page = university_page(url)
        except requests.HTTPError as exc:
            if exc.response is None or exc.response.status_code not in (404, 410):
                raise
            logger.warning("university_release_removed", url=url, status=exc.response.status_code)
            continue
        title = page.select_one("main h1")
        label = next((n for n in page.select("main h2.small-text")
                      if n.get_text(strip=True) == "Published"), None)
        date = label.find_next_sibling() if label else None
        body = page.select_one("main section.news-content .wysiwyg")
        if not title or not date or not body:
            raise ValueError("University release lacks a title, publication date or body")
        stamp = pendulum.from_format(date.get_text(strip=True), "MMMM D, YYYY", tz="America/Chicago")
        for node in body.select("figure, aside, script, style"):
            node.decompose()
        paragraphs = [node.get_text(" ", strip=True) for node in body.select("p, li")]
        entries.append(feedparser.FeedParserDict(title=title.get_text(" ", strip=True),
                       link=url, published=stamp.isoformat(), summary="\n\n".join(paragraphs)))
    if not entries:
        raise ValueError("No listed university release is available")
    return feedparser.FeedParserDict(bozo=False, entries=entries, feed={"title": "University of Mississippi News"})


def verified_release(item, stamp):
    page = university_page(item.link)
    canonical = page.select_one('link[rel="canonical"][href]')
    published = page.select_one('meta[property="article:published_time"][content]')
    # Related stories also have bylines, so bind every field to the title's own article.
    title = page.select_one("article header.entry-header h1")
    article = title.find_parent("article") if title else None
    if not article:
        raise ValueError("Missing university release headline")
    author = article.select_one("header.entry-header .byline a[href]")
    content = article.select_one(".entry-content")
    if not content:
        raise ValueError("Missing university release text")
    # Lists inside the release often carry the only names of award winners or team members.
    blocks = content.select(":scope > p.wp-block-paragraph, :scope > :is(ul, ol).wp-block-list > li, "
                            ":scope > :is(h2, h3).wp-block-heading")
    paragraphs = [block.get_text().strip() for block in blocks]
    if (not canonical or canonical["href"] != item.link or not published
            or pendulum.parse(published["content"]) != stamp
            or not author or author["href"] != UM_AUTHOR or author.get_text(strip=True) != UM_BYLINE
            or title.get_text().strip() != unescape(item.title)
            or not any(p.name == "p" and p.get_text(strip=True) for p in blocks)):
        raise ValueError("University release metadata or body could not be verified")
    # Keep the verified source credit in the extract, alongside the reporter's byline.
    paragraphs.insert(0, "Byline: " + author.get_text(strip=True))
    return feedparser.FeedParserDict(
        title=title.get_text().strip(), link=item.link, published=item.published,
        published_parsed=item.published_parsed, summary="\n\n".join(paragraphs))


def syndicated_university_news(hours: int):
    """Accept only complete, attributed UM releases, never the publisher's general news."""
    response = university_response(UM_AUTHOR + "feed/")
    feed = feedparser.parse(response.content)
    if response.status_code != 200 or feed.bozo or not feed.version or not feed.entries:
        raise ValueError("University author feed unavailable")
    entries = []
    failures = 0
    for item in feed.entries[:10]:
        url = item.get("link", "")
        stamp = parse_entry_date(item)
        if (not SYNDICATED_RELEASE.fullmatch(url) or item.get("author") != UM_BYLINE
                or not item.get("published_parsed") or not stamp or not item.get("title")):
            logger.warning("unverified_university_feed_item")
            failures += 1
            continue
        if not is_within_window(stamp, hours):
            continue
        try:
            entries.append(verified_release(item, stamp))
        except (requests.RequestException, ValueError) as exc:
            failures += 1
            logger.warning("unverified_university_page", url=url, error=str(exc))
    if failures and not entries:
        raise ValueError("No verified university items in author feed")
    return feedparser.FeedParserDict(bozo=False, filtered=True, entries=entries, feed={"title": UM_BYLINE})


def read_local_feed(url: str, *, public_records: bool = False):
    """Retry one failed read before any entries enter the publisher."""
    feed = feedparser.parse(url)
    # feedparser wraps failed connections in bozo_exception. An empty feed
    # or a recoverable XML warning alone does not justify a second request.
    error = feed.get("bozo_exception")
    reason = error.reason if isinstance(error, URLError) else error
    status = feed.get("status")
    disconnected = (not feed.entries and not status
                    and isinstance(reason, (ConnectionRefusedError, ConnectionResetError, TimeoutError)))
    # Two scheduled records reads failed with a misplaced XML declaration.
    # Retry the exact URL, including a pinned SHA, before considering any items.
    bad_response = public_records and (
        status in (500, 502, 503, 504)
        or (status in (None, 200) and isinstance(error, SAXParseException))
    )
    if disconnected or bad_response:
        logger.warning("local_feed_read_retry", status=status, error_type=type(reason).__name__)
        time.sleep(2)
        feed = feedparser.parse(url)
    if public_records and isinstance(feed.get("bozo_exception"), SAXParseException):
        raise ValueError("Public records XML could not be parsed completely")
    if public_records and feed.get("status") not in (None, 200):
        raise ValueError("Public records feed returned an unsuccessful HTTP status")
    return feed


def parse_feed(url: str, hours: int = 48) -> Optional[dict[str, Any]]:
    """Parse an RSS/Atom feed from URL.

    Args:
        url: URL of the RSS feed.
        hours: Avoid fetching stale articles from the backup author feed.

    Returns:
        Parsed feed dictionary or None if parsing failed.
    """
    logger.info("parsing_feed", url=url)

    try:
        if url == UNIVERSITY_NEWS:
            try:
                feed = university_news()
            except requests.HTTPError as exc:
                if exc.response is None or exc.response.status_code != 403:
                    raise
                logger.warning("university_newsroom_unavailable", status=403, backup=UM_AUTHOR)
                feed = syndicated_university_news(hours)
        elif url == BLOOD_NEWS:
            feed = oxford_blood_notices()
        elif url == PUBLIC_RECORDS:
            records_url = PUBLIC_RECORDS
            if revision := os.getenv("PUBLIC_RECORDS_COMMIT"):
                if not re.fullmatch(r"[0-9a-f]{40}", revision):
                    raise ValueError("Expected a full MississippiNewsGroup commit SHA")
                logger.info("reading_verified_public_records_revision", revision=revision)
                records_url = PUBLIC_RECORDS.replace("/main/", f"/{revision}/")
            feed = read_local_feed(records_url, public_records=True)
        elif urlsplit(url).hostname == "fetchrss.com":
            feed = read_local_feed(url)
        else:
            feed = feedparser.parse(url)

        # Check for parsing errors
        if feed.bozo and feed.bozo_exception:
            logger.warning(
                "feed_parse_warning",
                url=url,
                error=str(feed.bozo_exception),
            )
            # Continue anyway - feedparser often recovers

        if not feed.entries:
            logger.info("feed_empty", url=url)
            return feed

        logger.info(
            "feed_parsed",
            url=url,
            entry_count=len(feed.entries),
            feed_title=feed.feed.get("title", "Unknown"),
        )

        return feed

    except Exception as e:
        logger.error("feed_parse_error", url=url, error=str(e))
        return None


def get_entry_content(entry: dict[str, Any]) -> str:
    """Extract the best available content from an RSS entry.

    Prefers full content over summary.

    Args:
        entry: RSS entry dictionary.

    Returns:
        Content string (may be HTML).
    """
    # Try content first (usually full article)
    if "content" in entry and entry["content"]:
        # content is usually a list
        contents = entry["content"]
        if isinstance(contents, list) and len(contents) > 0:
            return contents[0].get("value", "")

    # Fall back to summary
    if "summary" in entry:
        return entry.get("summary", "")

    # Last resort: description
    return entry.get("description", "")


def get_entry_link(entry: dict[str, Any]) -> Optional[str]:
    """Get the link URL from an RSS entry.

    Args:
        entry: RSS entry dictionary.

    Returns:
        Link URL or None.
    """
    # Direct link attribute
    if "link" in entry and entry["link"]:
        return entry["link"]

    # Links list
    if "links" in entry and entry["links"]:
        for link in entry["links"]:
            if link.get("rel") == "alternate" or link.get("type") == "text/html":
                return link.get("href")
        # Return first link as fallback
        return entry["links"][0].get("href")

    return None


def get_entry_title(entry: dict[str, Any]) -> str:
    """Get the title from an RSS entry.

    Args:
        entry: RSS entry dictionary.

    Returns:
        Title string.
    """
    return entry.get("title", "Untitled")
