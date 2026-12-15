"""Identify a university release even when its distribution URL changes."""

import re

SYNDICATOR = "https://www.thelocalvoice.net/oxford/"
UM_AUTHOR = SYNDICATOR + "author/university-of-mississippi/"
UM_BYLINE = "University of Mississippi"
SYNDICATED_RELEASE = re.compile(re.escape(SYNDICATOR) + r"([a-z0-9-]+)/?")
OFFICIAL_RELEASE = re.compile(r"https://olemiss\.edu/news/\d{4}/\d{2}/([a-z0-9-]+)/index\.html")


def release_slug(url: str) -> str:
    match = OFFICIAL_RELEASE.fullmatch(url) or SYNDICATED_RELEASE.fullmatch(url)
    return match[1] if match else ""


def same_release(slug: str, url: str) -> bool:
    # Publishers can hyphenate punctuation differently (e.g. US and U.S.).
    return bool(slug) and slug.replace("-", "") == release_slug(url).replace("-", "")
