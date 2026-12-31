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
cases = [[{'id': 6182, 'slug': 'lafayette-county-ema-schedules-weekly-outdoor-warning-siren-tests-2', 'link': 'https://oxfordmsnews.com/lafayette-county-news/lafayette-county-ema-schedules-weekly-outdoor-warning-siren-tests-2/', 'status': 'publish', 'date_gmt': '2026-12-30T22:13:57', 'modified_gmt': '2026-12-30T22:13:57', 'author': 2, 'categories': [6], 'featured_media': 6181, 'tags': [87, 96]}, {'title': '85f1b0a7813fdbc976a6e0adfd31993c9dcf04918bffd254849793f8ef0acdb8', 'content': '0f5498f5a60ad1f95736197a1028165c5475a25b313da61b2e11575f8108f257', 'excerpt': '81cd5366ed69396f43b3cbdaaff5fa6d524be7c6d86f243ba57418ddaf37ba26'}, '1617820170377553', ['Lafayette County’s siren test report form', 'county map of outdoor warning sirens']]]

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
    require(raw.count("using a linked form") == 1 and "arcgis.com" not in raw and "lafayettems.com" not in raw, "Check existing links")
    body = raw.replace("using a linked form", 'using <a href="https://survey123.arcgis.com/share/5597f78cc14a4e2abf173b88d5cf3b4a">Lafayette County’s siren test report form</a>')
    addition = '<p>Readers can also check the <a href="https://lafayettems.com/how-do-i/where-are-the-tornado-sirens-located/">county map of outdoor warning sirens</a>.</p>' + chr(10)
    return endpoint, body.replace(marker, addition+marker)
ready = [checked(c) for c in cases]
print("Confirmed Oxford post 6182 with original sources and no pending revisions")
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
