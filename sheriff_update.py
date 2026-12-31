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
require(datetime.now(timezone.utc) < datetime(2027, 1, 1, 6, tzinfo=timezone.utc), "Update expired")
username = os.environ["WORDPRESS_USERNAME"]
password = os.environ["WORDPRESS_APP_PASSWORD"]
client = WordPressClient(site, username, password)
cases = [[{'id': 6180, 'slug': 'lafayette-county-sheriffs-dec-30-report-lists-143-building-checks-and-nine-traffic-stops', 'link': 'https://oxfordmsnews.com/oxford-news/lafayette-county-sheriffs-dec-30-report-lists-143-building-checks-and-nine-traffic-stops/', 'status': 'publish', 'date_gmt': '2026-12-30T19:12:25', 'modified_gmt': '2026-12-30T19:12:25', 'author': 2, 'categories': [5], 'featured_media': 6179, 'tags': [28, 99]}, {'title': '2bc4792687f1b5990e21e36b68be2907e8f5a2648f4700ec6d48527f2ebb61a0', 'content': '851258a0016c712a8f4d62bbbcabc9724e91347dd105cc2ae996c1335ad22c39', 'excerpt': 'b0944c6270481beab4dee5c0451da9abe9c616d3bdad52486cd03869763d5a3b'}, '1499020445760584', ['The office also recorded one follow-up and four entries it labeled “information.” The report gives no further details about those entries.']], [{'id': 6196, 'slug': 'lafayette-county-sheriff-lists-48-extra-patrols-and-one-traffic-stop-in-dec-31-report', 'link': 'https://oxfordmsnews.com/oxford-news/lafayette-county-sheriff-lists-48-extra-patrols-and-one-traffic-stop-in-dec-31-report/', 'status': 'publish', 'date_gmt': '2026-12-31T19:02:07', 'modified_gmt': '2026-12-31T19:02:07', 'author': 2, 'categories': [5], 'featured_media': 6195, 'tags': [28, 99]}, {'title': 'c506ef4512717160102b1379a061bd78777a25f44910713705dacf8232df8cca', 'content': 'd7737ec9ffa269b65b57590142ff1dac58fa9e6c4c72e52d1cfcdff9664150b9', 'excerpt': '4c031fed20e1357c02000b323f592439e70c721a659bbd680135c66a17fa1e37'}, '1500076945654934', ['The sheriff’s office listed one entry for harassment and one for petit larceny. It also recorded five entries under “service process,” a separate category from the five service calls.']]]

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
print("Confirmed Oxford posts 6180 and 6196 with original sources and no pending revisions")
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
