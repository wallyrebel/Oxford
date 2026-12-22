"""Narrow checks for updates that arrive under different source URLs."""

import re
from datetime import timedelta

from rss_to_wp.feeds.filter import parse_entry_date
from rss_to_wp.feeds.parser import get_entry_content, get_entry_link
from rss_to_wp.rewriter.quality import normalized, plain_text

SHERIFF = re.compile(r"https://(?:www\.)?facebook\.com/426605489668757/posts/\d+/?(?:\?.*)?$")
BOOSTERS = re.compile(r"https://(?:www\.)?facebook\.com/1466705215464710/posts/\d+/?(?:\?.*)?$")
HIGHWAY = re.compile(r"\b(?:hwy|highway)\.?\s*(\d+[a-z]?)\s+(north|south|east|west)\b")
# The sheriff's short updates repeat the landmark but can omit a cross highway.
# Keep these separate from the older, route-only lane announcements.
LANDMARK = r"([a-z0-9][a-z0-9' -]{0,64}?)"
LOCAL_CLOSURE = re.compile(
    rf"road closure[.:]? {HIGHWAY.pattern} is (?:currently )?shut down near {LANDMARK}"
    r"(?: and (?:hwy|highway)\.? \d+[a-z]?)? due to an accident[.!]?"
    r"(?: we will update when the road ?way is clear and back open[.!]?)?"
    r"(?: please use caution in the area[.!]?)?"
)
LOCAL_OPENING = re.compile(
    rf"update[.:]? {HIGHWAY.pattern} near {LANDMARK} is back open to traffic[.!]?"
)
# A lane diversion can be reported as "Hwy 6 west and County Road 313
# on the west bound side", then cleared with the road and side reversed.
# Require both directions to agree and keep these keys separate from road closures.
BOUND_SIDE = r"on the \2 ?bound side"
COUNTY_ROAD = r"(?:county road|cr) (\d+[a-z]?)"
DIVERSION = re.compile(
    rf"traffic accident[.:]? please slow down and use caution in the area of {HIGHWAY.pattern} "
    rf"(?:and|near) {COUNTY_ROAD} {BOUND_SIDE}[.!]? the (right|left) lane is shut down "
    r"(?:at this time )?and traffic is being directed into the (right|left) lane(?: at this time)?[.!]?"
)
DIVERSION_CLEARED = re.compile(
    rf"update[.:]? {HIGHWAY.pattern} {BOUND_SIDE} near {COUNTY_ROAD} "
    r"is back open(?: to traffic)?[.!]?"
)


def outdated_closures(entries: list[dict]) -> set[str]:
    """Hold an earlier shutdown when the sheriff has already cleared that road.

    Inspect the full window, including already processed reopening announcements.
    Do not infer that a partial reopening or a different stretch is all clear.
    """
    openings = {}
    closures = []
    for entry in entries:
        link = get_entry_link(entry) or ""
        if not SHERIFF.fullmatch(link):
            continue
        when = parse_entry_date(entry)
        if not when or not when.tzinfo:
            continue
        text = normalized(plain_text(get_entry_content(entry)))
        routes = set(HIGHWAY.findall(text))
        if len(routes) != 1:
            continue
        route = routes.pop()
        if cleared := DIVERSION_CLEARED.fullmatch(text):
            openings.setdefault(("diversion", *cleared.groups()), []).append(when)
        elif diversion := DIVERSION.fullmatch(text):
            if diversion[4] != diversion[5]:
                closures.append((("diversion", *diversion.group(1, 2, 3)), when, link))
        elif opening := LOCAL_OPENING.fullmatch(text):
            openings.setdefault(opening.groups(), []).append(when)
        elif closure := LOCAL_CLOSURE.fullmatch(text):
            closures.append((closure.groups(), when, link))
        elif ("roadway open" in text and re.search(r"\bhas (?:been )?cleared\b", text)
                and re.search(r"\blanes are (?:back )?open\b", text)
                and not re.search(r"\b(?:one lane|partial\w*|remain\w*|closed|blocked)\b", text)):
            openings.setdefault(route, []).append(when)
        elif "roadway shutdown" in text and "lanes are blocked" in text:
            closures.append((route, when, link))
    return {
        link for route, when, link in closures
        if any(timedelta(0) < opened - when <= timedelta(hours=6)
               for opened in openings.get(route, []))
    }


def words(text: str) -> str:
    return " ".join(re.findall(r"\w+", normalized(text).replace("&", " and ")))


def booster_result(link: str, content: str) -> tuple[str, str] | None:
    """Extract the winner and donor only from the club's daily raffle template."""
    if not BOOSTERS.fullmatch(link):
        return None
    match = re.search(
        r"\bday \d{1,2} winner of the 30 days of christmas raffle is "
        r"(.{3,100}?) thank you to (.{3,100}?) for your gift donation\b",
        words(plain_text(content)),
    )
    if match and all(len(v.split()) >= 2 for v in match.groups()):
        return match[1], match[2]
    return None


def same_drawing(result: tuple[str, str], html: str) -> bool:
    """Require the same club, winner and donor, not just a shared raffle title."""
    text = " " + words(plain_text(html)) + " "
    return (
        "facebook.com/1466705215464710/posts/" in html
        and " oxford charger booster club " in text
        and bool(re.search(r"\b(?:drawing|raffle)\b", text))
        and all(f" {name} " in text for name in result)
    )
