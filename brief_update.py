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
require(datetime.now(timezone.utc) < datetime(2026, 12, 26, 1, tzinfo=timezone.utc), "Update expired")
username = os.environ["WORDPRESS_USERNAME"]
password = os.environ["WORDPRESS_APP_PASSWORD"]
client = WordPressClient(site, username, password)
cases = [[{'id': 6097, 'slug': 'susan-willis-named-day-24-gift-2-winner-in-oxford-charger-booster-club-raffle', 'link': 'https://oxfordmsnews.com/sports/oxford-sports/susan-willis-named-day-24-gift-2-winner-in-oxford-charger-booster-club-raffle/', 'status': 'publish', 'date_gmt': '2026-12-25T06:37:43', 'modified_gmt': '2026-12-25T06:37:43', 'author': 2, 'categories': [9], 'featured_media': 6096, 'tags': [94, 95]}, {'title': '5d4aa32d5ffc7b934798100cde9daa41cab17682b8da317852788c3cbc4d0d37', 'content': 'b8c887d5912eeb8f9c7b78963ab4d9e958e1734dcd9ecba882d41018da2008ac', 'excerpt': 'f69a798bb2c49371cb683af338f5d35ab616922d764e246a290727de7adbe6ce'}, '1821614153307146', ['Willis won a $250 First Watch gift card. The club’s prize announcement lists 390 as the winning number.']], [{'id': 6099, 'slug': 'melissa-spinks-named-day-24-winner-of-oxford-charger-booster-club-raffle', 'link': 'https://oxfordmsnews.com/sports/oxford-sports/melissa-spinks-named-day-24-winner-of-oxford-charger-booster-club-raffle/', 'status': 'publish', 'date_gmt': '2026-12-25T06:37:53', 'modified_gmt': '2026-12-25T06:37:53', 'author': 2, 'categories': [9], 'featured_media': 6098, 'tags': [94, 95]}, {'title': 'a0f5e99823147d1925c1d152f83a2eaf54496473dda34532bf458c4973c1597b', 'content': '5239c9a8eb117af624207a56963e6352368fd0d101637b6dd350d75cd9bb23e1', 'excerpt': '80c81562bd17b6cc34a208005822571d46185f8f7a3811b9d8bacb1cdc60b392'}, '1821523786649516', ['Spinks won $250 in cash. The club’s prize announcement lists 525 as the winning number.']], [{'id': 6103, 'slug': 'lafayette-county-sheriffs-office-seeks-owner-of-dog-found-near-fox-trail', 'link': 'https://oxfordmsnews.com/lafayette-county-news/lafayette-county-sheriffs-office-seeks-owner-of-dog-found-near-fox-trail/', 'status': 'publish', 'date_gmt': '2026-12-25T07:15:29', 'modified_gmt': '2026-12-25T07:15:29', 'author': 2, 'categories': [6], 'featured_media': 6102, 'tags': [87, 91]}, {'title': 'f922f546f52642caebf5a7d614b840ba1a18e18fe1b3810c592f8fbd54fc9fa4', 'content': 'f2a57e4893040ef821a0de765266ce61c196e19ebc61842ab33aa36aac600efd', 'excerpt': 'bb059666b9db4e7e67f741a39732471667c01928224ec0b9c26cadf69983abf9'}, '1492873019708660', ['The photograph shared by the sheriff’s office shows a dark-coated dog with a white patch on its chest.']], [{'id': 6105, 'slug': 'lafayette-county-emergency-management-shares-christmas-safety-message', 'link': 'https://oxfordmsnews.com/lafayette-county-news/lafayette-county-emergency-management-shares-christmas-safety-message/', 'status': 'publish', 'date_gmt': '2026-12-25T12:40:45', 'modified_gmt': '2026-12-25T12:40:45', 'author': 2, 'categories': [6], 'featured_media': 6104, 'tags': [87, 96]}, {'title': '2a91928c67d461744a5bfa9da8820d69bdf15447d6b4c152844c67f3b442c518', 'content': '1c3d03df3597e5354b1a8afcfdf59ed7292215428bed363082ea90005c21fe0a', 'excerpt': 'a3083a719f0c5d23ead5ba3714636627aea837c21f3402d0c12a1558263b196b'}, '1612126690946901', ['The card also names Taylor, Oxford, Yocona, Burgess, Denmark, Abbeville and College Hill.']]]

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
    if expected["id"] == 6103:
        old = "The post did not identify the dog"
        require(raw.count(old)==1, "Check sheriff language")
        raw = raw.replace(old, "The caption did not identify the dog")
        marker = "<p>People with information"
    if expected["id"] == 6105:
        marker = "<p>For people traveling"
    require(raw.count(marker) == 1, "Check insertion point")
    return endpoint, raw.replace(marker, addition+marker)


ready = [checked(c) for c in cases]
print("Confirmed four Oxford posts with original sources and no pending revisions")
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
