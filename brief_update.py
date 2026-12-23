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
require(datetime.now(timezone.utc) < datetime(2026, 12, 24, 5, tzinfo=timezone.utc), "Update expired")
username = os.environ["WORDPRESS_USERNAME"]
password = os.environ["WORDPRESS_APP_PASSWORD"]
client = WordPressClient(site, username, password)
cases = [[{'id': 6066, 'slug': 'lynlee-stacy-named-day-22-winner-of-oxford-charger-booster-club-raffle', 'link': 'https://oxfordmsnews.com/sports/oxford-sports/lynlee-stacy-named-day-22-winner-of-oxford-charger-booster-club-raffle/', 'status': 'publish', 'date_gmt': '2026-12-23T04:55:49', 'modified_gmt': '2026-12-23T04:55:49', 'author': 2, 'categories': [9], 'featured_media': 6065, 'tags': [94, 95]}, {'title': '14068ccbf44e934201bb8b731b617d56cb16bae4da53e9ab6e6c43cc8216fe20', 'content': 'bb9705c7460de9ec569af845f1d066712f8e86edc983043b0363f77d704ac8cd', 'excerpt': '3262efa73777c28d7103cf02a43067766976d56adaa2135e040826badc0b7904'}, '1819011706900724', ['Stacy won a six-class package at Core Oxford. The club’s graphic shows the winning number, 353, above her name.']], [{'id': 6070, 'slug': 'oxford-school-district-announces-third-annual-charger-winter-break-elf-scavenger-hunt', 'link': 'https://oxfordmsnews.com/oxford-news/oxford-school-district-announces-third-annual-charger-winter-break-elf-scavenger-hunt/', 'status': 'publish', 'date_gmt': '2026-12-23T18:29:28', 'modified_gmt': '2026-12-23T18:29:28', 'author': 2, 'categories': [5], 'featured_media': 6069, 'tags': [86, 87]}, {'title': 'a498ea59b647da9851801d61d5ea0e4d1797110de5db72d31c2ecab386c163cb', 'content': '87b533a2e070fbfda6754fbe4c55abe1a128afadffaeb8e98ecf3861ae21d218', 'excerpt': '3b19106163f4deea93c8ace0384b2c8b5b327af08163a0e0479dcda6b738f845'}, '1677723254393755', ['The hunt runs from Dec. 19 through Dec. 31. The district’s clues point to stops including Neilson’s on the Square, University Sporting Goods, Oxford Floral and Connie’s Chicken. Players can also visit either Chick-fil-A in Oxford.', 'Families can play together or enter individually. Each code scanned and photo submitted earns one entry. For two entries, players can include an item they bought at the participating business in their photo.', 'The district asks players to fill out the form carefully so it can reach the winner. It plans to announce the winner Jan. 5 on the Oxford School District Facebook page.']]]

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
    require(raw.count(marker) == 1 and source in raw, "Source changed")
    addition = "".join("<p>" + html.escape(x,quote=False) + "</p>\n" for x in paragraphs)
    return endpoint, raw.replace(marker, addition+marker)


ready = [checked(c) for c in cases]
print("Confirmed both posts with original sources and no pending revisions")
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
