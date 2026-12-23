"""Checks that do not rely on a model approving its own output."""

import hashlib
import html
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from bs4 import BeautifulSoup
from rss_to_wp.university import SYNDICATED_RELEASE


class EditorialSkipError(ValueError):
    """Source needs editorial attention; do not publish or repeatedly buy rewrites."""


def plain_text(value: str) -> str:
    soup = BeautifulSoup(value, "html.parser")
    for node in soup(["script", "style", "nav", "footer", "header"]):
        node.decompose()
    return re.sub(r"\s+", " ", html.unescape(soup.get_text(" "))).strip()


def normalized(value: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(value).replace("’", "'")).strip().casefold()


UNAVAILABLE = re.compile(
    r"\b(?:this\s+)?(?:content|post|page|video|story)\s+(?:(?:is|isn't|is not|isn’t)\s+)?"
    r"(?:currently\s+|temporarily\s+)?(?:unavailable|not available|isn.t available)\b"
    r"|\bprivacy settings\b|\bshared (?:it )?with (?:a )?(?:small group|limited audience)\b"
    r"|\b(?:unable|failed) to (?:access|retrieve|fetch) (?:the )?(?:content|post|article)\b"
    r"|\b(?:log in|login|sign in) to (?:continue|view (?:this|the) (?:content|post))\b"
    r"|\b(?:no (?:article|content) provided|access denied|enable javascript and cookies)\b",
    re.I,
)


def source_check(title: str, content: str) -> str:
    text = plain_text(content)
    if UNAVAILABLE.search(plain_text(title) + " " + text):
        raise EditorialSkipError("unavailable_or_restricted_source")
    if len(text) < 40 or len(text.split()) < 7:
        raise EditorialSkipError("insufficient_source_text")
    if len(text) > 24000:
        raise EditorialSkipError("source_exceeds_review_limit")
    return text


def canonical_source(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.netloc or parts.username:
        raise EditorialSkipError("invalid_source_url")
    query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k not in {"fbclid", "gclid"}
    ]
    return urlunsplit(
        (parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip("/"), urlencode(query), "")
    )


def source_fingerprint(title: str, content: str) -> str:
    return hashlib.sha256(normalized(title + " " + plain_text(content)).encode()).hexdigest()


# Only expand a whole hour in a clock expression when the source gives
# exactly that time and meridiem. A time cannot also substantiate a count.
WHOLE_HOUR = re.compile(r"(?<![\w:.,])(?P<hour>1[0-2]|[1-9])\s*(?P<half>[ap])\.?m\b", re.I)
EXACT_HOUR = re.compile(r"(?<![\w:.,])(?P<hour>1[0-2]|[1-9]):00\s*(?P<half>[ap])\.?m\b", re.I)


def expand_supported_hours(draft: str, source: str) -> str:
    clock = {(m["hour"], m["half"].lower()) for m in EXACT_HOUR.finditer(source)}

    def expand(match: re.Match) -> str:
        if (match["hour"], match["half"].lower()) in clock:
            return match["hour"] + ":00 " + match["half"] + "m"
        return match.group()

    return WHOLE_HOUR.sub(expand, draft)


def numeric_details(text: str) -> set[str]:
    # Preserve the value when AP style changes "7th" to "7" or "1,000" to "1000".
    return {
        re.sub(r"(?:st|nd|rd|th)$", "", n, flags=re.I).replace(",", "")
        for n in re.findall(r"(?<!\w)\d+(?:[.,:]\d+)*(?:st|nd|rd|th)?(?!\w)", text, re.I)
    }


CALENDAR_DATE = re.compile(
    r"\b(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?"
    r"|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
    r"\.?\s+(0?[1-9]|[12]\d|3[01])(?:st|nd|rd|th)?\b(?![.:,]\d|\s*%)"
    r"(?:,?\s+((?:19|20)\d{2})\b)?", re.I
)


def calendar_dates(text: str) -> set[tuple[str, int]]:
    """Retain explicit month/day facts even when spelling and ordinals change."""
    return {(month[:3].lower(), int(day)) for month, day, _ in CALENDAR_DATE.findall(text)}


def source_context(url: str, configured: str = "") -> str:
    """Only expand publisher identities verified by an editor, never an ambiguous acronym."""
    if SYNDICATED_RELEASE.fullmatch(url):
        return ("Verified byline: University of Mississippi. The Local Voice hosts this copy. "
                "Attribute the facts directly to the University of Mississippi. "
                "The publishing system credits the host separately in the source link.")
    parts = urlsplit(url)
    if parts.hostname in {"facebook.com", "www.facebook.com", "m.facebook.com"} and (
        parts.path.startswith("/1344354927730591/posts/") or parts.path.startswith("/OxfordSD/")
    ):
        return "Publisher: Oxford School District in Oxford, Mississippi. OSD means Oxford School District; OHS means Oxford High School."
    return configured


def validate_draft(draft: dict, source: str, context: str = "") -> dict:
    if set(draft) != {"headline", "excerpt", "paragraphs"}:
        raise EditorialSkipError("invalid_draft_fields")
    if not all(isinstance(draft[k], str) and draft[k].strip() for k in ("headline", "excerpt")):
        raise EditorialSkipError("empty_headline_or_excerpt")
    paragraphs = draft["paragraphs"]
    if not isinstance(paragraphs, list) or not 1 <= len(paragraphs) <= 16:
        raise EditorialSkipError("invalid_paragraphs")
    if not all(isinstance(p, str) and p.strip() for p in paragraphs):
        raise EditorialSkipError("empty_paragraph")
    combined = " ".join([draft["headline"], draft["excerpt"], *paragraphs])
    if "oxford donor center" in source.casefold():
        comparison = r"\b(?:extended|expanded|longer|shorter|reduced|shortened)\s+hours\b"
        if re.search(comparison, combined, re.I) and not re.search(comparison, source, re.I):
            raise EditorialSkipError("Give the donor center's exact times without inferring a change in duration.")
    missing_dates = calendar_dates(source) - calendar_dates(combined)
    if missing_dates:
        labels = sorted({match.group() for match in CALENDAR_DATE.finditer(source)
                         if (match[1][:3].lower(), int(match[2])) in missing_dates})
        raise EditorialSkipError("omitted_source_calendar_date: Retain " + ", ".join(labels))
    dated_source = {(m[:3].lower(), int(d), y) for m, d, y in CALENDAR_DATE.findall(source) if y}
    dated_draft = {(m[:3].lower(), int(d), y) for m, d, y in CALENDAR_DATE.findall(combined) if y}
    for year in {date[2] for date in dated_source}:
        if not any(date[2] == year for date in dated_source & dated_draft):
            raise EditorialSkipError(f"Retain {year} alongside an event date that gives that year in the source.")
    if re.search(r"<[^>]+>|```", combined):
        raise EditorialSkipError("markup_in_plain_text_draft")
    if UNAVAILABLE.search(combined):
        raise EditorialSkipError("placeholder_in_draft")
    if re.search(
        r"\b(?:did not|does not|has not|have not|didn['’]t|doesn['’]t)"
        r"\s+(?:provide|specify|include|give|offer|state|identify|release|announce)\b"
        r"[^.!?]{0,140}\b(?:details?|information|dates?|times?|locations?|names?)\b"
        r"|\bno (?:additional|further|other) (?:details|information)\b", combined, re.I
    ):
        raise EditorialSkipError("source_absence_filler")
    if len(draft["headline"]) > 180 or len(draft["excerpt"]) > 450:
        raise EditorialSkipError("oversized_headline_or_excerpt")
    if len(set(normalized(p) for p in paragraphs)) != len(paragraphs):
        raise EditorialSkipError("repeated_paragraph")
    if "Oxford School District" in context and re.search(
        r"\b(?:Oregon|Osceola) (?:School District|High School)", combined, re.I
    ):
        raise EditorialSkipError("wrong_school_district")
    # The model checker also checks names, spelled-out numbers, dates and attribution.
    unsupported = numeric_details(expand_supported_hours(combined, source)) - numeric_details(source)
    if unsupported:
        raise EditorialSkipError("unsupported_numeric_detail: " + ", ".join(sorted(unsupported)))
    for quote in re.findall(r'[“"]([^“”"]{12,})[”"]', combined):
        if normalized(quote) not in normalized(source):
            raise EditorialSkipError("unsupported_direct_quote")
    return {
        "headline": draft["headline"].strip(),
        "excerpt": draft["excerpt"].strip(),
        "body": "\n".join(f"<p>{html.escape(p.strip())}</p>" for p in paragraphs),
    }
