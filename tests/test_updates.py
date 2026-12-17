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
WIN = ("Day 16 winner of the 30 Days of Christmas raffle is… Pat & Sam Smith ❤️ "
       "Thank you to Local Store for your gift donation!")
POST = ('<p>Pat and Sam Smith won the Oxford Charger Booster Club drawing. '
        'Local Store donated the prize.</p><a href="' + CLUB + '4">Source</a>')


def notice(key, minutes, summary):
    stamp = datetime.now(timezone.utc) - timedelta(minutes=minutes)
    return dict(link=BASE + str(key), title="Alert", summary=summary, published=stamp.isoformat())


def test_old_shutdown_cannot_follow_newer_reopening_even_on_retry(tmp_path, monkeypatch):
    closed, opened = notice(1, 60, CLOSE), notice(2, 20, OPEN)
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
