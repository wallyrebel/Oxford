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
require(datetime.now(timezone.utc) < datetime(2026, 12, 25, 0, tzinfo=timezone.utc), "Update expired")
username = os.environ["WORDPRESS_USERNAME"]
password = os.environ["WORDPRESS_APP_PASSWORD"]
client = WordPressClient(site, username, password)
cases = [[{'id': 6084, 'slug': 'kate-wallace-named-day-23-winner-of-oxford-charger-booster-club-raffle', 'link': 'https://oxfordmsnews.com/sports/oxford-sports/kate-wallace-named-day-23-winner-of-oxford-charger-booster-club-raffle/', 'status': 'publish', 'date_gmt': '2026-12-24T05:40:59', 'modified_gmt': '2026-12-24T05:40:59', 'author': 2, 'categories': [9], 'featured_media': 6083, 'tags': [94, 95]}, {'title': '9e0863cec12f98d689ae1fc72bb9957a6183ee70a63de115cd4715f5c4a30f3c', 'content': '342bc7defbc1b88dde4623784411c8d579055161c6cd8bac4e5773357a59dbe2', 'excerpt': '19f6bbb766c50fbbe740e73314b324ba7a95a3a1231179c4b0fb9f888eb0fa79'}, '1820213493447212', ['Wallace won a one-night stay at the Cotton House in Cleveland, Mississippi, with a $100 food and beverage credit. The club’s graphic lists 630 as the winning number.']]]

def checked(case):
    expected, hashes, source, paragraphs = case
    endpoint = client._api_url("posts/" + str(expected["id"]))
    for name in ["autosaves", "revisions"]:
        r = client.session.get(endpoint+"/"+name, params={"context": "edit", "per_page": 1},
                               timeout=20, allow_redirects=False)
        require(r.status_code == 200 and r.json() == [], "Check pending WordPress "+name+" on "+str(expected["id"]))
    r = client.session.get(endpoint, params={"context":"edit"}, timeout=20, allow_redirects=False)
    require(r.status_code == 200, "Cannot read original post")
    post = r.json()
    for field, value in expected.items():
        require((sorted(post[field]) if field=="tags" else post[field]) == value, "Changed "+field)
    for field, value in hashes.items():
        require(sha256(html.unescape(post[field]["rendered"].strip()).encode()).hexdigest() == value,
                "Changed "+field)
    raw = post["content"]["raw"]
    marker = "<p><em>Source:"
    require(raw.count(marker) == 1 and ("https://www.facebook.com/1466705215464710/posts/"+source) in raw, "Source changed")
    addition = "".join("<p>" + html.escape(x,quote=False) + "</p>\n" for x in paragraphs)
    return endpoint, raw.replace(marker, addition+marker)


ready = [checked(c) for c in cases]
print("Confirmed Oxford post 6084 with original sources and no pending revisions")
if os.environ["APPLY_UPDATE"] == "true":
    for case, (endpoint, body) in zip(cases, ready):
        require(checked(case) == (endpoint,body), "Reconcile concurrent edit")
        r = client.session.post(endpoint, json={"content":body},timeout=25,allow_redirects=False)
        require(r.status_code == 200,"Reconcile update before retry")
        p = r.json()
        for field,value in case[0].items():
            if field != "modified_gmt":
                require((sorted(p[field]) if field=="tags" else p[field]) == value,"Inspect "+field)
        require(p["content"]["raw"].strip()==body.strip(), "Inspect public article")
        print("Updated published post",p["id"])
