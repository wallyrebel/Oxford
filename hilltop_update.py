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
require(datetime.now(timezone.utc).date().isoformat() == "2026-12-21", "Update expired")
client = WordPressClient(base, os.environ["WORDPRESS_USERNAME"], os.environ["WORDPRESS_APP_PASSWORD"])
source = "https://www.facebook.com/426605489668757/posts/"
section = base + "/lafayette-county-news/"
follow = section + "hwy-7-south-near-hilltop-reopens-to-traffic/"
original = section + "lafayette-county-sheriffs-office-reports-highway-7-south-closure-near-hilltop-highway-328/"
title = "Sheriff’s office reports Highway 7 South reopened near Hilltop after closure"
excerpt = "In a Dec. 21 update, the Lafayette County Sheriff’s Office said Highway 7 South near Hilltop was back open to traffic."
note = (
    '<p><strong>Update, Dec. 21, 2026.</strong> The Lafayette County Sheriff’s Office '
    f'<a href="{source}1489164643412831">reported</a> that Highway 7 South near Hilltop '
    f'was back open to traffic. Read the <a href="{follow}">reopening notice</a>.</p>'
)


def read(n, link, stamp, hashes):
    r = client.session.get(client._api_url(f"posts/{n}"), params={"context": "edit"},
                           allow_redirects=False, timeout=20)
    require(r.status_code == 200, f"Edit access for {n} returned {r.status_code}")
    post = r.json()
    require(post["link"] == link and post["id"] == n and post["status"] == "publish"
            and post["author"] == 2 and post["featured_media"] == n - 1
            and post["date_gmt"] == stamp and post["categories"] == [6]
            and sorted(post["tags"]) == [87, 91], f"Identity or metadata changed on {n}")
    if n == 6018 and follow in post["content"]["raw"]:
        raise SystemExit("A follow-up is already present. Reconcile publicly without writing.")
    require(post["modified_gmt"] == stamp, f"Later edit on {n}, stopping")
    for key, expected in hashes.items():
        require(digest(post[key]["rendered"]) == expected, f"Changed {key} on {n}, stopping")
    print(f"Verified unchanged post {n}")
    return post


reopened = read(6016, follow, "2026-12-21T16:56:05", {
    "title": "d2ef2f98033e8319ee7ba9ea8714a61f3ec1ae60fbe74efb0ca1e5b3683dd73c",
    "content": "03dc24e6cc16b3ab3f822a238c1050d66625931d24473dc4cc89b1a4edd79aff",
    "excerpt": "c74674beff413f4027459156de30c8b78a64943199657224e9bbad067eec310d",
})
closed = read(6018, original, "2026-12-21T16:56:15", {
    "title": "2974b1a33b6e3cdd31d07293630f86dcad1996e04e4df1a1be30be4a09a9c517",
    "content": "31465937e39e02425533cbbf378e80954f0e2de09d112f98719f659a70c1d5e3",
    "excerpt": "618dca1b7334ede38a7d03e7469fd3f39d54842edf03fafa6d310edd89b0df4f",
})
require(source + "1489164643412831" in reopened["content"]["raw"]
        and source + "1489119080084054" in closed["content"]["raw"], "Source mismatch")
if os.environ["APPLY_UPDATE"] == "true":
    result = client.session.post(
        client._api_url("posts/6018"),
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
