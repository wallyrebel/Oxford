from datetime import datetime, timezone
from hashlib import sha256
import html
import os

from rss_to_wp.wordpress.client import WordPressClient



def require(value, reason):
    if not value:
        raise SystemExit(reason)


site = os.environ["WORDPRESS_BASE_URL"].rstrip("/")
require(site == "https://oxfordmsnews.com", "Different site")
require(datetime.now(timezone.utc) < datetime(2026, 12, 23, 6, tzinfo=timezone.utc), "Update expired")
username = os.environ["WORDPRESS_USERNAME"]
password = os.environ["WORDPRESS_APP_PASSWORD"]
client = WordPressClient(site, username, password)
expected = {'id': 6044, 'slug': 'oxford-charger-booster-club-names-zach-secoy-day-21-raffle-winner', 'link': 'https://oxfordmsnews.com/sports/oxford-sports/oxford-charger-booster-club-names-zach-secoy-day-21-raffle-winner/', 'categories': [9], 'status': 'publish', 'date_gmt': '2026-12-22T10:28:26', 'modified_gmt': '2026-12-22T10:28:26', 'author': 2, 'featured_media': 6043, 'tags': [94, 95]}
fingerprints = {'title': '35f087f379b2a032e7a5d906b29f457160ce9e9a0de42871d1c2aea87207ae80', 'content': '9c3043f453a4f24811495d3f1d5c4032b1a5e2b44a5bf0d9cd94e1944d6e16f5', 'excerpt': 'f82ca73e9754df35a9d020750d9fcf861101b70e793c9cb665e2621524da48ff'}
copy = {'headline': 'Zach Secoy wins $250 Ajax Diner gift card in Oxford booster club raffle', 'excerpt': 'The Oxford Charger Booster Club named Zach Secoy the Day 21 winner of its 30 Days of Christmas raffle. The winning ticket was No. 187.', 'body': '<p>Zach Secoy won a $250 gift card to Ajax Diner on Day 21 of the Oxford Charger Booster Club’s 30 Days of Christmas raffle.</p>\n<p>The club’s announcement pictured the winning ticket number, 187, above Secoy’s name. The club thanked Ajax Diner for donating the prize.</p>'}


def corrected():
    r = client.session.get(client._api_url("posts/6044"), params={"context":"edit"},
                           timeout=20, allow_redirects=False)
    require(r.status_code == 200, "Cannot read original post")
    p = r.json()
    for field, value in expected.items():
        current = sorted(p[field]) if field == "tags" else p[field]
        require(value == current, "Original metadata changed on " + field)
    for field, value in fingerprints.items():
        require(sha256(html.unescape(p[field]["rendered"].strip()).encode()).hexdigest() == value,
                "Original text changed on " + field)
    raw = p["content"]["raw"]
    require("1817672850367943" in raw and "Zach Secoy" in raw, "The announcement changed")
    marker = "<p><em>Source:"
    require(raw.count(marker) == 1 and raw.count("<p>") == 3, "Inspect source markup")
    return dict(title=copy["headline"],excerpt=copy["excerpt"],
                content=copy["body"]+"\n"+raw[raw.index(marker):])


data = corrected()
print("Verified article 6044, text fingerprints, metadata and reviewed revision")
if os.environ["APPLY_UPDATE"] == "true":
    require(corrected() == data,"Stop on concurrent changes")
    response = client.session.post(client._api_url("posts/6044"),json=data,timeout=25,allow_redirects=False)
    require(response.status_code==200,"Reconcile result before retry")
    current = response.json()
    require(current["link"] == expected["link"] and current["status"] == "publish"
            and current["featured_media"]==6043 and "187" in current["content"]["raw"] and "$250" in current["content"]["raw"],
            "Inspect public article")
    print("Updated published post 6044")
