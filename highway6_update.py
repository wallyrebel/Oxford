"""One-time Oxford editor's update to the original Dec. 21 closure report."""
import html
import os
from datetime import datetime, timezone
from hashlib import sha256

from rss_to_wp.wordpress.client import WordPressClient


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def digest(text):
    return sha256(html.unescape(text.strip()).encode()).hexdigest()


base = os.environ["WORDPRESS_BASE_URL"].rstrip("/")
require(base == "https://oxfordmsnews.com", "Different site, no write")
require(datetime.now(timezone.utc) < datetime(2026, 12, 22, 6, tzinfo=timezone.utc), "Update expired")
client = WordPressClient(base, os.environ["WORDPRESS_USERNAME"], os.environ["WORDPRESS_APP_PASSWORD"])
source = "https://www.facebook.com/426605489668757/posts/"
follow = 'https://oxfordmsnews.com/lafayette-county-news/highway-6-westbound-near-county-road-313-reopens/'
original = 'https://oxfordmsnews.com/lafayette-county-news/right-lane-shut-down-on-westbound-highway-6-near-county-road-313-sheriffs-office-says/'
title = 'Sheriff reports westbound Highway 6 reopened after lane closure near County Road 313'
excerpt = 'The Lafayette County Sheriff’s Office reported westbound Highway 6 back open near County Road 313 on Monday afternoon after a crash closed the right lane.'
note = '<p><strong>Update, Dec. 21, 2026.</strong> The Lafayette County Sheriff’s Office <a href="https://www.facebook.com/426605489668757/posts/1489440650051897">reported at 3:41 p.m.</a> that westbound Highway 6 near County Road 313 was back open. The office had announced the right-lane closure at 3:13 p.m. Both announcements preceded publication of this report. Read the <a href="https://oxfordmsnews.com/lafayette-county-news/highway-6-westbound-near-county-road-313-reopens/">reopening notice</a>.</p>'


def read(n, link, stamp, hashes):
    r = client.session.get(client._api_url(f"posts/{n}"), params={"context": "edit"},
                           allow_redirects=False, timeout=20)
    require(r.status_code == 200, f"Edit access for {n} returned {r.status_code}")
    post = r.json()
    require(post["link"] == link and post["id"] == n and post["status"] == "publish"
            and post["author"] == 2 and post["featured_media"] == n - 1
            and post["date_gmt"] == stamp and post["categories"] == [6]
            and sorted(post["tags"]) == [87, 91], f"Identity or metadata changed on {n}")
    if n == 6033 and follow in post["content"]["raw"]:
        raise SystemExit("A follow-up is already present. Reconcile publicly without writing.")
    require(post["modified_gmt"] == stamp, f"Later edit on {n}, stopping")
    for key, expected in hashes.items():
        require(digest(post[key]["rendered"]) == expected, f"Changed {key} on {n}, stopping")
    print(f"Verified unchanged post {n}")
    return post


reopened = read(6031, follow, '2026-12-21T23:13:17', {'title': '71d5b0f801abdd9bfe9b48993c6a40409e2a0d4092e762c43a46adf7dc966fac', 'content': 'bdbeec338f40d800b4abfcc171a62f9825bc4c04394d25fd877985abecf26c23', 'excerpt': 'ae1d686ce455a17d651aebb12bae1e692877985623b0fc3e359e04a3657be427'})
closed = read(6033, original, '2026-12-21T23:13:26', {'title': 'b0d0d37b2016d7fabb16b6408bbee631138d2f2ac7777a6ab21d95a2650abc87', 'content': '8ccd4537d0bc0491c0159355a6a8c709f281e626b83e4dc3ea61f504087c0519', 'excerpt': 'aec0ff3d0c76d8e28eac107398e4b9a0c17b42fa8dcc2a63c8d04a1c52639e14'})
require(source + "1489440650051897" in reopened["content"]["raw"]
        and source + "1489425143386781" in closed["content"]["raw"], "Source mismatch")
if os.environ["APPLY_UPDATE"] == "true":
    result = client.session.post(
        client._api_url("posts/6033"),
        json={"title": title, "content": note + "\n" + closed["content"]["raw"], "excerpt": excerpt},
        allow_redirects=False, timeout=25,
    )
    require(result.status_code == 200, f"Update returned {result.status_code}. Check public page.")
    item = result.json()
    require(item["link"] == original and item["status"] == "publish"
            and follow in item["content"]["rendered"], "Check returned post")
    print("Updated the original closure with the reopening. Verify both public pages.")
else:
    print("Read-only check passed. No posts changed.")
