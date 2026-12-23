import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import feedparser
import pytest

from rss_to_wp.cli import process_entry, process_feed
from rss_to_wp.config import AppSettings, FeedConfig, load_feeds_config
from rss_to_wp.feeds.filter import generate_entry_key, is_within_window, parse_entry_date
from rss_to_wp.rewriter.openai_client import (
    BOUT_CHECK, CHECK_PROMPT, NOTICE_CHECK, SCORE_CHECK, OpenAIRewriter, checker_prompt,
)
from rss_to_wp.rewriter.quality import (
    EditorialSkipError,
    canonical_source,
    source_check,
    validate_draft,
)
from rss_to_wp.storage.dedupe import DedupeStore
from rss_to_wp.wordpress.client import WordPressClient

SOURCE = "All OSD schools and offices will be closed Monday, Sept. 7 for Labor Day. Have a safe and happy long weekend, Chargers!"
TITLE = "Labor Day closure"
LINK = "https://www.facebook.com/1344354927730591/posts/1554233276742754"
DRAFT = {
    "headline": "Oxford schools to close Sept. 7 for Labor Day",
    "excerpt": "Oxford School District announced the holiday closure.",
    "paragraphs": [
        "Oxford School District announced that all schools and offices will be closed Monday, Sept. 7 for Labor Day."
    ],
}


def rewriter(responses):
    obj = OpenAIRewriter("test-key")
    obj.client = Mock()
    obj.client.chat.completions.create.side_effect = [
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    finish_reason="stop",
                    message=SimpleNamespace(refusal=None, content=json.dumps(r)),
                )
            ],
            usage=None,
        )
        for r in responses
    ]
    return obj


def facts():
    return {
        "usable": True,
        "reason": "A complete school closure notice",
        "facts": [
            {
                "fact": "Schools closed Sept. 7",
                "evidence": "schools and offices will be closed Monday, Sept. 7 for Labor Day",
            }
        ],
    }


@pytest.mark.parametrize(
    "text",
    [
        "This content isn't available right now. The owner may have shared it with a small group.",
        "Content unavailable due to privacy settings or deletion.",
        "This post is currently unavailable. Log in to continue.",
        "Unable to retrieve the article. No content provided.",
        "<p>Some event information.</p><p>Privacy settings prevented access to this post.</p>",
    ],
)
def test_unavailable_sources_cost_nothing(text):
    obj = rewriter([])
    with pytest.raises(EditorialSkipError):
        obj.rewrite(text, "Community notice")
    obj.client.chat.completions.create.assert_not_called()


def package():
    return ("Newsroom copy:\n" + DRAFT["paragraphs"][0] +
            "\nThe closing covers offices too.\nReporting notes: " + SOURCE)


def test_records_copy_is_checked_against_separate_evidence():
    obj = rewriter([facts(), {"excerpt": DRAFT["excerpt"]}, {"approved": True, "issues": []}])
    article = obj.rewrite(package(), DRAFT["headline"], records_feed=True, source_url=LINK)
    assert article["headline"] == DRAFT["headline"]
    assert article["body"] == f"<p>{DRAFT['paragraphs'][0]}</p>\n<p>The closing covers offices too.</p>"
    calls = obj.client.chat.completions.create.call_args_list
    assert [c.kwargs["response_format"]["json_schema"]["name"] for c in calls] == [
        "extract_facts", "write_excerpt", "check_article",
    ]
    inputs = [json.loads(c.kwargs["messages"][1]["content"]) for c in calls]
    assert all(i["source_text"] == SOURCE and not i["original_title"] for i in inputs)
    assert DRAFT["headline"] not in str(inputs[0])
    assert inputs[-1]["draft"]["paragraphs"][-1] == "The closing covers offices too."
    assert calls[-1].kwargs["messages"][0]["content"] == CHECK_PROMPT


@pytest.mark.parametrize("points,approved", [(16, True), (14, False)])
def test_score_review_keeps_team_identity_and_requires_approval(points, approved):
    notes = "MaxPreps basketball. Oxford first, Drew second. Fourth quarter 14–16."
    copy = f"Drew scored {points} points in the fourth quarter, according to MaxPreps."
    package_text = f"Newsroom copy:\n{copy}\nNewsroom excerpt: {copy}\nReporting notes: {notes}"
    extracted = {"usable": True, "reason": "Game sheet",
                 "facts": [{"fact": "Fourth-quarter scoring", "evidence": "Fourth quarter 14–16"}]}
    decision = {"approved": approved, "issues": [] if approved else ["Drew scored 16, not 14"]}
    obj = rewriter([extracted, decision])
    args = (package_text, "Oxford and Drew fourth-quarter scoring")
    if approved:
        assert obj.rewrite(*args, records_feed=True, source_url=LINK)["body"] == f"<p>{copy}</p>"
    else:
        with pytest.raises(EditorialSkipError, match="checker_rejected"):
            obj.rewrite(*args, records_feed=True, source_url=LINK)
    extract, check = obj.client.chat.completions.create.call_args_list
    assert SCORE_CHECK not in extract.kwargs["messages"][0]["content"]
    assert check.kwargs["messages"][0]["content"] == CHECK_PROMPT + SCORE_CHECK
    assert check.kwargs["model"] == obj.check_model
    payload = json.loads(check.kwargs["messages"][1]["content"])
    assert payload["source_text"] == notes
    assert payload["draft"]["paragraphs"] == [copy]


def with_excerpt(value):
    return package().replace("Reporting notes:", f"Newsroom excerpt: {value}\nReporting notes:")


@pytest.mark.parametrize("accepted", [True, False])
def test_graphic_rows_only_come_from_reporting_notes_and_checker_can_reject(accepted):
    lines = ["Graphic transcript:", SOURCE, "Building A: 6 rooms", "Building B: 5 rooms"]
    submission = with_excerpt("School closure notice.").replace(SOURCE, "\n".join(lines))
    obj = rewriter([facts(), {"approved": accepted, "issues": [] if accepted else ["conflict"]}])
    if accepted:
        article = obj.rewrite(submission, TITLE, records_feed=True)
        assert "Building A" not in article["body"]
    else:
        with pytest.raises(EditorialSkipError, match="checker_rejected"):
            obj.rewrite(submission, TITLE, records_feed=True)
    check = obj.client.chat.completions.create.call_args_list[-1].kwargs
    prompt, message = check["messages"]
    assert prompt["content"].startswith(CHECK_PROMPT)
    assert "swapped counts" in prompt["content"]
    evidence = json.loads(message["content"])
    assert evidence["source_rows"] == lines
    assert evidence["source_text"] == " ".join(lines)
    assert not evidence["original_title"]
    assert check["model"] == obj.check_model


def test_wrestling_guidance_is_scoped_and_preserves_other_checks():
    assert checker_prompt(SOURCE) == CHECK_PROMPT
    assert checker_prompt("Basketball final") == CHECK_PROMPT + SCORE_CHECK
    assert checker_prompt("USA Wrestling results") == CHECK_PROMPT + BOUT_CHECK
    assert checker_prompt("Technical fall", notice_rows=True) == CHECK_PROMPT + BOUT_CHECK + NOTICE_CHECK


def test_reversed_bout_in_editor_copy_stays_held():
    lines = ["Wrestling results:", "Varsity final", "Casey pinned Alex in the championship final."]
    source = "\n".join(lines)
    submission = (
        "Newsroom copy:\nAlex pinned Casey in the championship final.\n"
        "Newsroom excerpt:\nAlex won the varsity wrestling title.\nReporting notes:\n" + source
    )
    extraction = {"usable": True, "reason": "Final result", "facts": [
        {"fact": "Casey won by pin", "evidence": "Casey pinned Alex"}
    ]}
    obj = rewriter([extraction, {"approved": False, "issues": ["Winner reversed"]}])
    with pytest.raises(EditorialSkipError, match="checker_rejected"):
        obj.rewrite(submission, "Alex wins wrestling title", records_feed=True)
    calls = obj.client.chat.completions.create.call_args_list
    assert len(calls) == 2
    prompt, message = calls[-1].kwargs["messages"]
    assert BOUT_CHECK in prompt["content"]
    payload = json.loads(message["content"])
    assert NOTICE_CHECK not in prompt["content"]
    assert payload["source_text"] == " ".join(lines)
    assert payload["source_rows"] == lines
    assert payload["draft"]["paragraphs"] == ["Alex pinned Casey in the championship final."]


def test_wrestling_rows_cannot_be_injected_from_an_ordinary_feed():
    text = "Wrestling results:\n" + SOURCE
    obj = rewriter([facts(), DRAFT, {"approved": True, "issues": []}])
    obj.rewrite(text, TITLE)
    check = obj.client.chat.completions.create.call_args_list[-1].kwargs
    assert "source_rows" not in json.loads(check["messages"][-1]["content"])


def test_graphic_rows_do_not_override_numeric_checks():
    submission = with_excerpt("32 buildings will close.").replace(
        SOURCE, "Graphic transcript:\n" + SOURCE + "\nBuilding A: 6 rooms"
    )
    with pytest.raises(EditorialSkipError, match="unsupported_numeric_detail"):
        rewriter([facts()]).rewrite(submission, TITLE, records_feed=True)


def test_editor_excerpt_is_checked_without_becoming_evidence_or_body_copy():
    excerpt = DRAFT["excerpt"]
    obj = rewriter([facts(), {"approved": True, "issues": []}])
    result = obj.rewrite(with_excerpt(excerpt), DRAFT["headline"], records_feed=True)
    assert result["excerpt"] == excerpt
    assert excerpt not in result["body"] and "Newsroom excerpt:" not in result["body"]
    calls = obj.client.chat.completions.create.call_args_list
    assert [c.kwargs["response_format"]["json_schema"]["name"] for c in calls] == [
        "extract_facts", "check_article",
    ]
    inputs = [json.loads(c.kwargs["messages"][1]["content"]) for c in calls]
    assert all(i["source_text"] == SOURCE and not i["original_title"] for i in inputs)
    assert excerpt not in str(inputs[0])
    assert inputs[-1]["draft"]["excerpt"] == excerpt


def test_editor_excerpt_cannot_supply_numbers_or_override_checker():
    with pytest.raises(EditorialSkipError, match="unsupported_numeric_detail"):
        rewriter([facts()]).rewrite(with_excerpt("32 schools will close."), TITLE, records_feed=True)
    obj = rewriter([facts(), {"approved": False, "issues": ["Different schools"]}])
    with pytest.raises(EditorialSkipError, match="checker_rejected"):
        obj.rewrite(with_excerpt(DRAFT["excerpt"]), TITLE, records_feed=True)
    assert obj.client.chat.completions.create.call_count == 2


@pytest.mark.parametrize("value", ["", "First\nSecond", "First Newsroom excerpt: Second"])
def test_ambiguous_editor_excerpt_fails_before_model_calls(value):
    with pytest.raises(EditorialSkipError, match="invalid_records_package"):
        rewriter([]).rewrite(with_excerpt(value), TITLE, records_feed=True)


def test_editor_excerpt_marker_in_evidence_is_rejected():
    with pytest.raises(EditorialSkipError, match="invalid_records_package"):
        rewriter([]).rewrite(package() + "\nNewsroom excerpt: Unsupported", TITLE, records_feed=True)


def test_checker_can_still_hold_newsroom_copy():
    reject = {"approved": False, "issues": ["Conflicting information"]}
    summary = {"excerpt": DRAFT["excerpt"]}
    obj = rewriter([facts(), summary, reject, summary, reject])
    with pytest.raises(EditorialSkipError, match="checker_rejected"):
        obj.rewrite(package(), TITLE, records_feed=True)


def test_unverified_number_in_newsroom_title_cannot_validate_itself():
    summary = {"excerpt": DRAFT["excerpt"]}
    obj = rewriter([facts(), summary, summary])
    with pytest.raises(EditorialSkipError, match="unsupported_numeric_detail"):
        obj.rewrite(package(), "32 schools to close", records_feed=True)


def test_missing_reporting_notes_fail_closed():
    with pytest.raises(EditorialSkipError, match="invalid_records_package"):
        rewriter([]).rewrite("Newsroom copy: " + SOURCE, TITLE, records_feed=True)


@pytest.mark.parametrize("content", [package(), with_excerpt("Unverified summary.")])
def test_other_feeds_cannot_switch_to_copy_mode(content):
    obj = rewriter([facts(), DRAFT, {"approved": True, "issues": []}])
    obj.rewrite(content, TITLE, source_url=LINK)
    calls = obj.client.chat.completions.create.call_args_list
    assert calls[1].kwargs["response_format"]["json_schema"]["name"] == "write_article"


def test_real_phone_outage_is_not_a_placeholder():
    assert source_check(
        "Phone line temporarily unavailable",
        "The sheriff's office phone line is down. In an emergency, call 911.",
    )


def test_ordinal_dates_can_be_written_in_ap_style():
    assert validate_draft(DRAFT, SOURCE.replace("7 for", "7th for"), "Oxford School District")


def test_short_factual_notice_passes_all_three_stages():
    obj = rewriter([facts(), DRAFT, {"approved": True, "issues": []}])
    result = obj.rewrite(SOURCE, TITLE, source_url=LINK)
    assert result["body"].startswith("<p>Oxford School District")
    calls = obj.client.chat.completions.create.call_args_list
    assert [c.kwargs["model"] for c in calls] == ["gpt-6-luna", "gpt-5.6-luna", "gpt-5.4-mini"]
    assert all("max_completion_tokens" in c.kwargs and "max_tokens" not in c.kwargs for c in calls)
    assert "temperature" not in calls[1].kwargs
    assert SOURCE in calls[2].kwargs["messages"][1]["content"]
    for call in calls:
        request = json.loads(call.kwargs["messages"][1]["content"])
        assert request["checked_at_oxford"]
        assert "checked_at_utc" not in request and "rss_timestamp_not_event_date" not in request
    assert calls[2].kwargs["response_format"]["json_schema"]["strict"] is True


def test_extractor_cannot_invent_its_evidence():
    extraction = facts()
    extraction["facts"][0]["evidence"] = "School will reopen on Sept. 8."
    obj = rewriter([extraction, extraction])
    with pytest.raises(EditorialSkipError, match="evidence_not_in_source"):
        obj.rewrite(SOURCE, TITLE)
    assert obj.client.chat.completions.create.call_count == 2


def test_repaired_evidence_still_requires_independent_article_approval():
    bad = facts()
    bad["facts"][0]["evidence"] = "Unverified reopening date"
    obj = rewriter([bad, facts(), DRAFT, {"approved": True, "issues": []}])
    result = obj.rewrite(SOURCE, TITLE, source_url=LINK)
    assert result["headline"] == DRAFT["headline"]
    assert obj.client.chat.completions.create.call_count == 4


@pytest.mark.parametrize(
    "change,reason",
    [
        ({"headline": "Oregon School District closure"}, "wrong_school_district"),
        ({"paragraphs": ["Schools will reopen on Sept. 8."]}, "unsupported_numeric_detail"),
        (
            {"paragraphs": ['The superintendent said, "We will reopen the schools tomorrow."']},
            "unsupported_direct_quote",
        ),
        ({"paragraphs": ["<script>alert(1)</script>"]}, "markup_in_plain_text"),
        ({"paragraphs": ["The district announced a closure."] * 2}, "repeated_paragraph"),
        ({"paragraphs": ["The post did not provide additional details."]}, "source_absence_filler"),
        ({"paragraphs": ["The district did not provide additional details about the threshold."]}, "source_absence_filler"),
        ({"paragraphs": ["No further details were available."]}, "source_absence_filler"),
    ],
)
def test_known_hallucinations_and_unsafe_output_are_blocked(change, reason):
    with pytest.raises(EditorialSkipError, match=reason):
        validate_draft({**DRAFT, **change}, SOURCE, "Oxford School District")


def test_checker_failure_never_returns_a_publishable_article():
    rejection = {"approved": False, "issues": ["Unsupported attribution"]}
    obj = rewriter([facts(), DRAFT, rejection, DRAFT, rejection])
    with pytest.raises(EditorialSkipError, match="checker_rejected"):
        obj.rewrite(SOURCE, TITLE, source_url=LINK)
    assert obj.client.chat.completions.create.call_count == 5


def test_corrected_draft_requires_a_fresh_check_against_original_source():
    rejection = {"approved": False, "issues": ["Remove unsupported attribution"]}
    obj = rewriter([facts(), DRAFT, rejection, DRAFT, {"approved": True, "issues": []}])
    assert obj.rewrite(SOURCE, TITLE, source_url=LINK)["headline"] == DRAFT["headline"]
    calls = obj.client.chat.completions.create.call_args_list
    assert calls[3].kwargs["response_format"]["json_schema"]["name"] == "revise_article"
    assert SOURCE in calls[3].kwargs["messages"][1]["content"]
    assert SOURCE in calls[4].kwargs["messages"][1]["content"]
    assert calls[4].kwargs["response_format"]["json_schema"]["name"] == "check_article"


def test_deterministic_repair_still_requires_independent_approval():
    filler = {**DRAFT, "paragraphs": ["The post did not specify a calendar date."]}
    obj = rewriter([facts(), filler, DRAFT, {"approved": True, "issues": []}])
    assert obj.rewrite(SOURCE, TITLE, source_url=LINK)["headline"] == DRAFT["headline"]
    calls = obj.client.chat.completions.create.call_args_list
    assert len(calls) == 4
    assert SOURCE in calls[3].kwargs["messages"][1]["content"]
    assert calls[3].kwargs["response_format"]["json_schema"]["name"] == "check_article"


def test_dated_closure_cannot_become_an_undated_upcoming_notice():
    draft = {"headline": "Oxford road closure", "excerpt": "A city road will close.",
             "paragraphs": ["East Jackson Avenue will close for repairs."]}
    with pytest.raises(EditorialSkipError, match="omitted_source_calendar_date"):
        validate_draft(draft, "East Jackson Avenue will close on Tuesday Sept 8th.")


def test_calendar_date_spelling_and_ordinals_are_equivalent():
    from rss_to_wp.rewriter.quality import calendar_dates
    assert calendar_dates("September 8th and January 1") == calendar_dates("Sept. 8 and Jan. 1st")


def test_county_rates_are_not_mistaken_for_event_dates():
    from rss_to_wp.rewriter.quality import calendar_dates
    assert calendar_dates("June 3.2%, July 3%, August 2.6%. Updated Nov. 24.") == {("nov", 24)}


def test_event_preserves_the_supplied_year_with_a_corresponding_date():
    source = "Drop off Nov. 24, 2026. The walk is Nov. 26, 2026."
    draft = {"headline": "Donation drop-off and walk", "excerpt": "Community calendar",
             "paragraphs": ["Drop off Nov. 24. The walk is Nov. 26."]}
    with pytest.raises(EditorialSkipError, match="Retain 2026"):
        validate_draft(draft, source)
    draft["paragraphs"] = ["Drop off Nov. 24, 2026. The walk is Nov. 26."]
    assert validate_draft(draft, source)["headline"] == draft["headline"]


def test_truncated_api_response_is_an_operational_failure():
    obj = rewriter([])
    obj.client.chat.completions.create.side_effect = None
    obj.client.chat.completions.create.return_value = SimpleNamespace(
        choices=[
            SimpleNamespace(
                finish_reason="length", message=SimpleNamespace(content="{}", refusal=None)
            )
        ]
    )
    with pytest.raises(RuntimeError, match="incomplete"):
        obj.rewrite(SOURCE, TITLE)


def settings():
    return AppSettings(
        _env_file=None,
        openai_api_key="test-key",
        wordpress_base_url="https://example.com",
        wordpress_username="editor",
        wordpress_app_password="test-password",
    )


def entry(i):
    return {
        "id": str(i),
        "link": f"https://example.com/news/{i}",
        "title": f"Notice {i}",
        "summary": SOURCE,
        "published": datetime.now(timezone.utc).isoformat(),
    }


def test_duplicates_do_not_starve_unseen_articles_or_dry_run_consume_them(tmp_path, monkeypatch):
    feed = FeedConfig(name="Local", url="https://example.com/feed", max_per_run=2)
    entries = [entry(i) for i in range(8)]
    store = DedupeStore(tmp_path / "state.db")
    # The newest five are duplicates; old code sliced them before deduplication.
    for e in entries[-5:]:
        store.mark_processed(generate_entry_key(e, feed.url), feed.url, e["title"], e["link"])
    monkeypatch.setattr("rss_to_wp.cli.parse_feed", lambda _, hours: SimpleNamespace(entries=entries))
    publish = Mock(return_value={"id": 0, "link": "dry-run://not-published"})
    monkeypatch.setattr("rss_to_wp.cli.process_entry", publish)
    monkeypatch.setattr("rss_to_wp.cli.time.sleep", lambda _: None)
    result = process_feed(feed, settings(), store, Mock(), None, True, 48, Mock())
    assert result[0] == 2
    assert publish.call_count == 2
    assert store.get_processed_count() == 5


def test_rejected_source_is_remembered_until_text_changes(tmp_path):
    store = DedupeStore(tmp_path / "state.db")
    store.mark_rejected("x", "version1", "Placeholder", LINK, "unavailable")
    assert store.is_rejected("x", "version1")
    assert not store.is_rejected("x", "version2")
    assert store.get_processed_count() == 0
    assert store.get_rejected_entries()[0]["reason"] == "unavailable"


@pytest.mark.parametrize("missing", ["image", "category", "tags", "upload"])
def test_missing_required_publication_metadata_never_creates_post(monkeypatch, missing):
    monkeypatch.setattr(
        "rss_to_wp.cli.find_rss_image",
        lambda *a, **k: "https://example.com/photo.jpg" if missing != "image" else None,
    )
    monkeypatch.setattr(
        "rss_to_wp.cli.download_image", lambda *a: (b"image", "image.jpg", "image/jpeg")
    )
    monkeypatch.setattr("rss_to_wp.cli.find_fallback_image", lambda **k: None)
    wp = Mock()
    wp.upload_media.return_value = None if missing == "upload" else 100
    wp.get_or_create_category.return_value = None if missing == "category" else 5
    wp.get_or_create_tags.return_value = [] if missing == "tags" else [1, 2]
    writer = Mock()
    writer.rewrite.return_value = {
        "headline": TITLE,
        "excerpt": "A closure notice",
        "body": "<p>Notice</p>",
    }
    with pytest.raises(RuntimeError, match="required"):
        process_entry(
            entry(1),
            FeedConfig(
                name="Local", url="https://example.com/feed", default_category="Oxford News"
            ),
            settings(),
            writer,
            wp,
            False,
            Mock(),
        )
    wp.create_post.assert_not_called()


def test_complete_metadata_can_publish(monkeypatch):
    monkeypatch.setattr(
        "rss_to_wp.cli.find_rss_image", lambda *a, **k: "https://example.com/photo.jpg"
    )
    monkeypatch.setattr(
        "rss_to_wp.cli.download_image", lambda *a: (b"image", "image.jpg", "image/jpeg")
    )
    wp = Mock()
    wp.upload_media.return_value = 100
    wp.get_or_create_category.return_value = 5
    wp.get_or_create_tags.return_value = [1, 2]
    wp.create_post.return_value = {"id": 77, "link": "https://example.com/news"}
    writer = Mock()
    writer.rewrite.return_value = {
        "headline": TITLE,
        "excerpt": "A closure notice",
        "body": "<p>Notice</p>",
    }
    result = process_entry(
        entry(1),
        FeedConfig(name="Local", url="https://example.com/feed", default_category="Oxford News"),
        settings(),
        writer,
        wp,
        False,
        Mock(),
    )
    assert result["id"] == 77
    assert wp.create_post.call_args.kwargs["featured_media_id"] == 100
    assert wp.create_post.call_args.kwargs["category_id"] == 5
    assert wp.create_post.call_args.kwargs["tag_ids"] == [1, 2]


def test_duplicate_lookup_failure_defers_publication():
    wp = WordPressClient("https://example.com", "editor", "password")
    wp.session = Mock()
    wp.session.get.side_effect = RuntimeError("network down")
    with pytest.raises(RuntimeError, match="publishing deferred"):
        wp.create_post("News", "<p>News</p>", source_url=LINK)
    wp.session.post.assert_not_called()


def test_source_url_tracking_and_escaped_query_deduplication():
    assert (
        canonical_source("https://example.com/a?utm_source=x&id=7#top")
        == "https://example.com/a?id=7"
    )
    wp = WordPressClient("https://example.com", "editor", "password")
    wp.session = Mock()
    wp.session.get.return_value.json.return_value = [
        {"content": {"rendered": '<a href="https://example.com/a?id=7&amp;x=2">source</a>'}}
    ]
    assert wp.check_duplicate_by_source_url("https://example.com/a?id=7&x=2")


def test_feed_configuration_has_categories_tags_and_respects_enabled():
    feeds = load_feeds_config("feeds.yaml").feeds
    social = [f for f in feeds if f.name.startswith("Oxford News Feed ")]
    assert len(social) == 8 and all(f.max_per_run == 5 for f in social)
    university = next(f for f in feeds if f.url == "https://olemiss.edu/news/")
    assert university.max_per_run == 2
    assert all(f.default_category and f.default_tags for f in feeds)
    assert (
        FeedConfig(name="Legacy", url="https://example.com", category="News", enabled=False).enabled
        is False
    )
    assert (
        FeedConfig(name="Legacy", url="https://example.com", category="News").default_category
        == "News"
    )


def test_rss_dates_are_utc_and_future_entries_are_excluded():
    parsed = feedparser.parse(
        '<rss version="2.0"><channel><item><title>Notice</title><pubDate>Tue, 08 Sep 2026 12:00:00 GMT</pubDate></item></channel></rss>'
    )
    assert parse_entry_date(parsed.entries[0]).hour == 12
    assert not is_within_window(datetime.now(timezone.utc) + timedelta(days=1))


@pytest.mark.parametrize("at", ["9 a.m.", "9 AM", "9am"])
def test_whole_hour_preserves_the_time_on_a_notice(at):
    article = {**DRAFT, "paragraphs": [f"Schools will close at {at} on Sept. 7."]}
    validate_draft(article, SOURCE + " Closing time: 9:00 AM.")


@pytest.mark.parametrize("detail", ["9 p.m.", "9:30 a.m.", "9 meetings", "$9 fee", "8 a.m."])
def test_whole_hour_does_not_support_a_different_fact(detail):
    article = {**DRAFT, "paragraphs": [f"Sept. 7 notice: {detail}"]}
    with pytest.raises(EditorialSkipError, match="unsupported_numeric_detail"):
        validate_draft(article, SOURCE + " Closing time: 9:00 AM.")
