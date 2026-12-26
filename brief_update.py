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
require(datetime.now(timezone.utc) < datetime(2026, 12, 27, 1, tzinfo=timezone.utc), "Update expired")
username = os.environ["WORDPRESS_USERNAME"]
password = os.environ["WORDPRESS_APP_PASSWORD"]
client = WordPressClient(site, username, password)
cases = [[{'id': 6119, 'slug': 'rebecca-jolly-named-winner-of-oxford-charger-booster-club-raffle-gift', 'link': 'https://oxfordmsnews.com/sports/oxford-sports/rebecca-jolly-named-winner-of-oxford-charger-booster-club-raffle-gift/', 'status': 'publish', 'date_gmt': '2026-12-26T07:14:35', 'modified_gmt': '2026-12-26T07:14:35', 'author': 2, 'categories': [9], 'featured_media': 6118, 'tags': [94, 95]}, {'title': 'fe47816982f381ef816f62cb86651d3ae4d274b13c547d0d00a4a3f8d2067a54', 'content': 'b17462852b99a5cd9e07d5c6f947f856cbfe5c4230d0c58c50c8c33926c90ced', 'excerpt': 'aa38f209e349cdb6d6729ae928eb5ccd9241983539b3b945692d3b41d878bfb8'}, '1822810383187523', ["Jolly won $250 in cash. The club's prize graphic lists 279 as the winning number."]], [{'id': 6121, 'slug': 'jane-hall-named-winner-of-day-25-gift-in-oxford-charger-booster-club-raffle', 'link': 'https://oxfordmsnews.com/sports/oxford-sports/jane-hall-named-winner-of-day-25-gift-in-oxford-charger-booster-club-raffle/', 'status': 'publish', 'date_gmt': '2026-12-26T07:14:44', 'modified_gmt': '2026-12-26T07:14:44', 'author': 2, 'categories': [9], 'featured_media': 6120, 'tags': [94, 95]}, {'title': '4d5df8015ea1172ab7e5227f4c439931dc8fb9a9d1f519ad14ab33938a0230dc', 'content': 'a64764c9261eecaabe975a0bc4ffd508e253c4f61a7c91d22dec06b0759847ad', 'excerpt': '9e58c8bd1328d0364032f90bd249db3d3c96ae058038861d5b8eb38236d0b50d'}, '1822804833188078', ["Hall won a mattress from Nest & Wild. The club's prize graphic lists 599 as the winning number."]]]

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
print("Confirmed two Oxford posts with original sources and no pending revisions")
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
