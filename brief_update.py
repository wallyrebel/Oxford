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
require(datetime.now(timezone.utc) < datetime(2026, 12, 30, 6, tzinfo=timezone.utc), "Update expired")
username = os.environ["WORDPRESS_USERNAME"]
password = os.environ["WORDPRESS_APP_PASSWORD"]
client = WordPressClient(site, username, password)
cases = [[{'id': 6168, 'slug': 'capitol-police-arrest-19-year-old-in-connection-with-fatal-jackson-shooting', 'link': 'https://oxfordmsnews.com/mississippi-news/capitol-police-arrest-19-year-old-in-connection-with-fatal-jackson-shooting/', 'status': 'publish', 'date_gmt': '2026-12-29T22:40:21', 'modified_gmt': '2026-12-29T22:40:21', 'author': 2, 'categories': [3], 'featured_media': 6167, 'tags': [88, 89]}, {'title': 'd75dba0734468f1580af00f6c067fe5f135cd04a062a48693cc2ca61b16c2dcf', 'content': '000fb74f0bf34e7982e504db1a560ea9e3f7a92fa9d6965ee48e012a065b2a08', 'excerpt': '28bad27c600cc9207cbc03b5e949643382ae4eaeb466fba462cbc89e468a1a60'}, '1696778219160467', ['In its Dec. 29 news release, the department said officers served an arrest warrant in Jackson at about 8:50 a.m. that day. White was charged with murder, the department said.', 'The department said officers found Harris, 43, unresponsive in a vehicle at a Wingstop on Bobby Rush Boulevard on Oct. 11. The Hinds County coroner pronounced him dead at the scene.', 'The department said the investigation was ongoing as of Dec. 29. White is presumed innocent unless proven guilty.']]]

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
print("Confirmed Oxford post 6168 with original sources and no pending revisions")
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
