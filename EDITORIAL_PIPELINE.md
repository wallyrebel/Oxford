# Oxford editorial pipeline — September 8, 2026

Every candidate passes **extract → rewrite → check**. A useful short notice is allowed;
the default **200-word minimum is a soft writing target**, never a publication quota.
Use all relevant source details to make longer articles when possible. Do not pad or
invent background, quotes, future updates, dates, district names or reopening days.

### Oxford records desk

For original reporting on the network's Oxford public records feed only, the
RSS description can contain `Newsroom copy:` followed by one plain-text paragraph
per line and then `Reporting notes:` followed by separately verified evidence
and source links. Use the RSS title for the proposed headline. Keep the original
GUID, permalink and publication time on corrections.

An editor may add a single line beginning with `Newsroom excerpt:` after the
last paragraph and before `Reporting notes:`. Use one clear sentence specific
to the lead story. If the line is absent, the writer prepares the excerpt.
If a supplied excerpt fails review, the desk must correct the package before
it can run again. The publisher keeps the excerpt separate from the article body.

The extractor sees only the notes, publisher context and source URL.
The same date, number, quotation and independent factual
checks apply to the complete proposed article against the notes. A disputed
headline or body needs an editor to correct the underlying record. No model can
silently replace it. Older records and other feeds use the usual rewrite path.

| Stage | Default model | Input / output price per million tokens |
|---|---|---|
| Extract facts and verbatim supporting evidence | `gpt-6-luna` | $0.10 / $0.50 |
| Write the headline, excerpt and article | `gpt-5.6-luna` | $0.20 / $1.20 |
| Independently compare every claim with the original source | `gpt-5.4-mini` | $0.75 / $4.50 |

Prices checked against [GPT-6 Luna](https://developers.openai.com/api/docs/models/gpt-6-luna),
[Luna](https://developers.openai.com/api/docs/models/gpt-5.6-luna) and
[mini](https://developers.openai.com/api/docs/models/gpt-5.4-mini) documentation.
An illustrative article using 1,400/300 extraction tokens, 2,200/650 rewrite tokens
and 2,400/180 checking tokens costs about **$0.0041** in model tokens. Actual usage,
retries, source length and prices vary; logs record input/output tokens for each stage.
This excludes GitHub Actions, feed services and image providers.

## Required publication fields

Each published article must have a category, tags, and an uploaded featured image.
The eight existing feed URLs and names remain. Categories and source-specific tags
now match school/city/police, county, statewide, and Oxford sports coverage.

Images are tried in this order: **RSS/source image → Pexels → Unsplash**. Provider
credentials remain in GitHub secrets. No key is copied into code. A failed download
or upload defers publication for another run. Stock photographs carry a visible
illustration label and are not represented as images of the reported event.

## Publishing cadence and safeguards

- Oxford tries the university newsroom first. On HTTP 403 it checks the
  [University of Mississippi author feed](https://www.thelocalvoice.net/oxford/author/university-of-mississippi/feed/).
  Each release must match the article's canonical link, byline, title and publication
  timestamp. Only the release text is used. Posts credit both the university and
  The Local Voice. Both source paths are checked for duplicates in SQLite and WordPress.
- The blood service reader keeps only dated schedules for the Oxford address,
  including weekday ranges and closures. A verified feed with no qualifying items
  is an idle check. Retrieval or validation failures are logged separately.
- Date and time checks use Oxford local time. Feed timestamps control eligibility
  and do not supply announcement or event dates to the writer.

- Checks run four times per hour at minutes 7, 22, 37 and 52 UTC, allowing multiple
  articles daily when valid fresh sources are available. There is no one-post-per-day cap.
- Up to five approved stories per feed per run. Duplicates and rejected sources do
  not consume those five slots. The existing 48-hour source window stays in place.
- Source failures are rejected before model calls. The extraction stage must quote
  evidence actually present in the source. The checking stage receives the original
  source, not merely the extraction model's interpretation.
- A rejected draft gets at most one correction attempt, then the same independent
  checker reviews every sentence against the original source again. This adds bounded
  token cost only when a correction is attempted.
- Ambiguous or unsupported drafts are withheld. Shortness alone is not a rejection.
- Rejected source fingerprints are stored separately from published entries to avoid
  paying for the same failed source every 15 minutes. Changed text is reconsidered.
- `python -m rss_to_wp review` lists rejected sources and reasons. These need an editor;
  an automated evidence check is not a guarantee of real-world truth.
- API failures, incomplete outputs, duplicate-lookup failures, missing images and
  failed metadata creation do not produce a public article. Operational failures retry.
- Only escaped paragraph text becomes editorial HTML. Source instructions cannot
  authorize changes to prompts or checks. Claims, names, numbers and quotes are checked.
- Dry runs never consume publication history. Publishing jobs are serialized separately from preview jobs; the SQLite
  database is cached even after partial failure, with 30-day recovery artifacts.
- Manual verification runs do not send the scheduled publication-summary emails.

## Settings and verification

Repository **variables** `OPENAI_EXTRACTION_MODEL`, `OPENAI_REWRITE_MODEL`,
`OPENAI_CHECK_MODEL`, `TARGET_MIN_WORDS` and `TIMEZONE` override workflow defaults.
The legacy `OPENAI_MODEL` secret no longer silently forces the old single-pass model.
For local runs the rewrite setting remains `OPENAI_MODEL` in `.env`; see `.env.example`.
The API key, WordPress application password and image-provider secrets are preserved.

Run `python -m pytest -q` before deployment. CI runs the same regression tests on a
pull request and before every publishing run. First run Actions manually with
`dry_run=true`, optionally selecting one feed. Inspect its results, then enable
scheduled publication and inspect a published article's fields and source support.

To roll back code, revert the deployment commit/PR. Keep `data/processed.db`; reverting
or deleting publication history can cause duplicate work. Rejected entries are an
additive table, compatible with the old database. The old schedule remains recoverable
in Git history. Reverting code restores the old weaker editorial checks.

## Checking facts in source graphics

The feed publisher rewrites the source text before choosing an image. A successful
post can therefore miss information printed on a flyer. The twice-daily newsroom
recovery shift checks both sources held for insufficient text and published Oxford
briefs flagged for review by the network coverage report. This step depends on the
desktop shift running.

Match the original post ID to the configured feed and read its caption and images.
Use the organizer's own listings to confirm dates, locations, prices and eligibility.
Treat QR codes and links as leads. Check the destination before relying on it.
For an image with verified labels and values, start the reporting notes with
`Graphic transcript:` on its own line. Keep one field or grid row per line.
Include the original source, publication date and any verified caption separately.
The checker gets those rows as well as the normalized source text. Its verdict
is still required. Keep the proposed headline, excerpt and copy out of these notes.
Only use this format after inspecting the original image.

For wrestling photos without results, check the school schedule and the
official tournament brackets. Start the reporting notes with `Wrestling results:`
on its own line and keep one bout per line. Include the school labels from
the results. Record the date, weight, round, winner, loser,
method and elapsed time for each bout used in the story. Check the placement
match before assigning a place. The checker compares the bouts separately
and distinguishes pins from technical falls. An unresolved result stays
with the editor. A photo alone cannot identify a wrestler or prove a finish.

A clock reading such as 9 a.m. can match 9:00 AM in the evidence. This does
not supply evidence for a count of nine or an event at 9 p.m.

If a brief already exists, check its current text and pending work before making
a verified addition at the same URL. Preserve intervening edits. Check the public
headline, full article and source link afterward. Keep conflicting details in
editor notes.

## Scheduler recovery on September 8, 2026

Use **Oxford News Publisher** (`.github/workflows/publish_news.yml`) in Actions.
The previous `rss_to_wp.yml` registration stopped starting jobs even when active;
normal and force-cancel returned HTTP 409 for its ghost queued runs. Refreshing
its enabled state did not repair dispatch. A freshly registered workflow started
immediately. Historical run records are retained for diagnosis.

The replacement keeps the four hourly checks, existing accounts/secrets, feeds,
cache keys and recovery artifacts. Concurrency applies to the job, with separate
preview and publication groups. A preview cannot hold the production queue.
Do not re-enable the retired workflow or run a second publisher in parallel.
The branch-only push trigger used to verify recovery was removed before deployment.
