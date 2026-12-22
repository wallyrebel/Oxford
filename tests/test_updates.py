from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from rss_to_wp.cli import process_feed
from rss_to_wp.config import FeedConfig
from rss_to_wp.feeds.filter import generate_entry_key
from rss_to_wp.feeds.updates import booster_result, outdated_closures, same_drawing
from rss_to_wp.storage.dedupe import DedupeStore
from rss_to_wp.wordpress.client import WordPressClient

BASE = "https://www.facebook.com/426605489668757/posts/"
CLUB = "https://www.facebook.com/1466705215464710/posts/"
CLOSE = "Roadway Shutdown. Accident on Hwy 7 South. North and southbound lanes are blocked."
OPEN = "Roadway Open. The wreck on Highway 7 South has cleared. North and southbound lanes are back open."
HILLTOP_CLOSE = (
    "Road Closure<br>Hwy 7 South is currently shut down near Hilltop and Hwy 328 due to an accident. "
    "We will update when the road way is clear and back open. Please use caution in the area."
)
HILLTOP_OPEN = "Update<br>Hwy 7 South near Hilltop is back open to traffic."
LANE_CLOSE = (
    "Traffic Accident<br>Please slow down and use caution in the area of Hwy 6 west and county road "
    "313 on the west bound side. The right lane is shut down at this time and traffic is being "
    "directed into the left lane at this time."
)
LANE_OPEN = "Update<br>Hwy 6 west on the west bound side near county road 313 is back open."
WIN = ("Day 16 winner of the 30 Days of Christmas raffle is… Pat & Sam Smith ❤️ "
       "Thank you to Local Store for your gift donation!")
POST = ('<p>Pat and Sam Smith won the Oxford Charger Booster Club drawing. '
        'Local Store donated the prize.</p><a href="' + CLUB + '4">Source</a>')


def notice(key, minutes, summary):
    stamp = datetime.now(timezone.utc) - timedelta(minutes=minutes)
    return dict(link=BASE + str(key), title="Alert", summary=summary, published=stamp.isoformat())


@pytest.mark.parametrize("before,after", [
    (CLOSE, OPEN), (HILLTOP_CLOSE, HILLTOP_OPEN), (LANE_CLOSE, LANE_OPEN),
])
def test_old_shutdown_cannot_follow_newer_reopening_even_on_retry(tmp_path, monkeypatch, before, after):
    closed, opened = notice(1, 60, before), notice(2, 20, after)
    assert outdated_closures([closed, opened]) == {closed["link"]}
    assert outdated_closures([opened, closed]) == {closed["link"]}
    feed = FeedConfig(name="Sheriff", url="https://example.org/feed")
    store = DedupeStore(tmp_path / "state.db")
    store.mark_processed(generate_entry_key(opened, feed.url), feed.url, "Alert", opened["link"])
    monkeypatch.setattr("rss_to_wp.cli.parse_feed", lambda *_a, **_kw: SimpleNamespace(entries=[closed, opened]))
    publish = Mock()
    monkeypatch.setattr("rss_to_wp.cli.process_entry", publish)
    assert process_feed(feed, SimpleNamespace(timezone="UTC"), store, Mock(), None, False, 48, Mock()) == (0, 2, 0)
    publish.assert_not_called()


@pytest.mark.parametrize("update", [
    LANE_OPEN.replace("313", "313A"), LANE_OPEN.replace("west", "east"),
    LANE_OPEN.replace("west bound", "eastbound"), LANE_OPEN.replace("6", "16"),
    LANE_OPEN.replace("back open", "partially back open"),
    LANE_OPEN + " The right lane remains closed.",
    "Update Hwy 6 west near county road 313 is back open to traffic.",
])
def test_lane_clearance_requires_same_crossroad_and_side(update):
    assert not outdated_closures([notice(1, 48, LANE_CLOSE), notice(2, 20, update)])


def test_lane_diversion_requires_a_clear_newer_notice_from_the_sheriff():
    closed = notice(1, 60, LANE_CLOSE)
    opened = notice(2, 10, LANE_OPEN.replace("west bound", "westbound").replace("county road", "CR"))
    assert outdated_closures([closed, opened]) == {closed["link"]}
    assert not outdated_closures([closed, dict(opened, link=CLUB + "2")])
    assert not outdated_closures([closed, notice(2, 75, LANE_OPEN)])
    assert not outdated_closures([notice(1, 400, LANE_CLOSE), opened])
    for bad in (LANE_CLOSE.replace("west bound", "east bound"),
                LANE_CLOSE.replace("right lane", "left lane")):
        assert not outdated_closures([notice(1, 60, bad), opened])


@pytest.mark.parametrize("update", [
    HILLTOP_OPEN.replace("Hilltop", "Hilltop Road"),
    HILLTOP_OPEN.replace("South", "North"),
    HILLTOP_OPEN.replace("Hwy 7", "Highway 17"),
    HILLTOP_OPEN.replace("is back", "will be back"),
    HILLTOP_OPEN.replace("back open", "partially back open"),
    HILLTOP_OPEN + " One lane remains closed.",
    OPEN,
])
def test_ambiguous_or_other_update_cannot_suppress_local_closure(update):
    assert not outdated_closures([notice(1, 60, HILLTOP_CLOSE), notice(2, 11, update)])


def test_landmark_requires_later_sheriff_update_within_window():
    closed = notice(1, 60, HILLTOP_CLOSE)
    opened = notice(2, 11, HILLTOP_OPEN.replace("Hwy", "Highway"))
    assert outdated_closures([opened, closed]) == {closed["link"]}
    assert not outdated_closures([closed, dict(opened, link=CLUB + "2")])
    assert not outdated_closures([closed, notice(2, 61, HILLTOP_OPEN)])
    assert not outdated_closures([notice(1, 500, HILLTOP_CLOSE), opened])
    assert not outdated_closures([notice(1, 60, CLOSE), opened])
    extra = HILLTOP_CLOSE + " A second accident has blocked another intersection."
    assert not outdated_closures([notice(1, 60, extra), opened])


@pytest.mark.parametrize("text", [OPEN.replace("South", "North"), OPEN.replace("7", "17"),
                                  OPEN.replace("lanes are back open", "one lane remains blocked")])
def test_unrelated_or_partial_alert_does_not_cancel_closure(text):
    assert not outdated_closures([notice(1, 60, CLOSE), notice(2, 20, text)])


def test_same_route_other_incidents_and_other_publishers():
    assert not outdated_closures([notice(1, 20, CLOSE), notice(2, 60, OPEN)])
    assert not outdated_closures([notice(1, 500, CLOSE), notice(2, 20, OPEN)])
    assert not outdated_closures([notice(1, 60, CLOSE), dict(notice(2, 20, OPEN), link=CLUB + "2")])


def test_check_both_winner_and_donor_against_recent_club_coverage():
    result = booster_result(CLUB + "7", WIN)
    assert result == ("pat and sam smith", "local store")
    assert not booster_result(BASE + "7", WIN)
    assert not same_drawing(result, POST.replace("Smith", "Smithson"))
    assert not same_drawing(result, POST.replace("Local", "Another"))
    assert not same_drawing(result, POST.replace(CLUB, BASE))
    wp = WordPressClient("https://example.org", "editor", "password")
    wp.session = Mock()
    wp.session.get.return_value.json.return_value = [{"content": {"rendered": POST}}]
    assert wp.has_recent_drawing(result)
    params = wp.session.get.call_args.kwargs["params"]
    assert params["status"] == "any" and params["after"].endswith("Z")
