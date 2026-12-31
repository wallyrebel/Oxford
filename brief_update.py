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
cases = [[{'id': 6190, 'slug': 'oxford-school-district-reviews-its-most-popular-facebook-posts-from-2026', 'link': 'https://oxfordmsnews.com/oxford-news/oxford-school-district-reviews-its-most-popular-facebook-posts-from-2026/', 'status': 'publish', 'date_gmt': '2026-12-31T17:25:35', 'modified_gmt': '2026-12-31T17:25:35', 'author': 2, 'categories': [5], 'featured_media': 6189, 'tags': [86, 87]}, {'title': '915d4969742abe97b6c96727d4f85f5a2d98a94caa1234f6c8c2bf71f295bbfb', 'content': 'd711010543d6f8f99cb00aa1689a3fbf1e75dd01285a096736771d2f17e9d832', 'excerpt': '849a84668b4963334d3ccadd2ca02bea2d9ec70348e9f3211482e5165d10de0b'}, '1687014860131261', ['In January, Oxford High School opened its cafeteria as a meal site for about 350 lineworkers after an ice storm, according to the district’s retrospective. February’s post celebrated a national bronze medal for the high school cheerleaders.', 'The district recognized Cindy Bigham, assistant director of special education, as its March employee of the month. April’s photos showed the annual Teacher of the Year luncheon.', 'In May, the district announced Superintendent Bradley Roberson’s retirement effective June 30. The June post showed Oxford graduates back home to help with DK Metcalf’s football camp.', 'The July announcement offered district students free admission to regular-season home athletic events for 2026–27. It called for a GoFan ticket for each game and a parent or guardian to accompany students in sixth grade or below. August’s post showed the first day of school at Oxford High.', 'September brought recognition for seven National Merit semifinalists at Oxford High. In October, the district reported its 12th consecutive A rating.', 'In November, the district said Oxford Middle School’s 28-member Advanced Treble Choir was its first choir chosen to perform at the MSACDA/MMEA state conference. In December, teacher assistants Sierra Fox, Anna Waring and Jackson Harris received scholarships to pursue teaching licenses.']], [{'id': 6192, 'slug': 'oxford-police-urge-sober-rides-and-safe-plans-for-new-years-celebrations', 'link': 'https://oxfordmsnews.com/oxford-news/oxford-police-urge-sober-rides-and-safe-plans-for-new-years-celebrations/', 'status': 'publish', 'date_gmt': '2026-12-31T17:25:50', 'modified_gmt': '2026-12-31T17:25:50', 'author': 2, 'categories': [5], 'featured_media': 6191, 'tags': [87, 90]}, {'title': '681dd8ae2b9d234fe4e3b6f5b8abb0f700ed32c8d27921c5a801b77be7362629', 'content': '8a70e9fbe1e80d5148b49bbbd04eb1b2e0e94aec267695ceae713a50563afda5', 'excerpt': '79a057b9894316d9db2e26330d290eeb675214e6606a99b19c4ec4612bf07532'}, '1629973902498052', ['In a graphic accompanying the message, police advised choosing a ride before the celebration begins and listed a taxi as another option. Even one drink can affect driving, the department said. It urged people to keep friends who have been drinking from driving and help them find a safe ride home.']]]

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
print("Confirmed Oxford posts 6190 and 6192 with original sources and no pending revisions")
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
