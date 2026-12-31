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
require(datetime.now(timezone.utc) < datetime(2026, 12, 31, 6, tzinfo=timezone.utc), "Update expired")
username = os.environ["WORDPRESS_USERNAME"]
password = os.environ["WORDPRESS_APP_PASSWORD"]
client = WordPressClient(site, username, password)
cases = [[{'id': 6185, 'slug': 'stirling-pittman-named-day-30-winner-of-oxford-charger-booster-club-raffle', 'link': 'https://oxfordmsnews.com/sports/oxford-sports/stirling-pittman-named-day-30-winner-of-oxford-charger-booster-club-raffle/', 'status': 'publish', 'date_gmt': '2026-12-31T04:17:20', 'modified_gmt': '2026-12-31T04:17:20', 'author': 2, 'categories': [9], 'featured_media': 6184, 'tags': [94, 95]}, {'title': 'ba5b92d42c18d02080f3dd83d7fd48d39943fa5848061a01ad0acf83269d2411', 'content': '06d50a6180d2481d43db8a5607e2cf8c3d5fef5e07859e9fe0ad5d5e9d4126b6', 'excerpt': '3b962b0f66e6b53d28f17dc33e6bfdfaa52dd71f1a0f6d13676df409ad3ab270'}, '1828772399257988', ['The club’s graphic shows winning number 446 and lists a full-body stretch, compression therapy, cupping and scraping as the prize. It was the final drawing in the 30-day raffle.']]]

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
    require(raw.count(marker) == 1 and ("/posts/"+source+chr(34)) in raw, "Source changed")
    addition = "".join("<p>" + html.escape(x,quote=False) + "</p>\n" for x in paragraphs)
    require(raw.count(marker) == 1, "Check insertion point")
    return endpoint, raw.replace(marker, addition+marker)


ready = [checked(c) for c in cases]
print("Confirmed Oxford post 6185 with original sources and no pending revisions")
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
