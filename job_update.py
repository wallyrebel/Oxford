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
expected = {'id': 6053, 'slug': 'oxford-school-district-hiring-communications-specialist', 'link': 'https://oxfordmsnews.com/oxford-news/oxford-school-district-hiring-communications-specialist/', 'categories': [5], 'status': 'publish', 'date_gmt': '2026-12-22T23:40:34', 'modified_gmt': '2026-12-22T23:40:34', 'author': 2, 'featured_media': 6052, 'tags': [86, 87]}
fingerprints = {'title': '8e147ed182e7811dcd44b1f9aff9e9ad2a79d7a776235caecc00fb99fedd1a47', 'content': '1ff7ccf4cf8851570b8744291bee4bb8066e0ac63669918194adfaadff37f474', 'excerpt': '6008dbb27d567b870dd8d608545c3fbed0a1b84edad15e1ba3afc9ffc5069423'}
copy = {'headline': 'Oxford School District lists pay of $25.03 to $33.73 an hour for communications specialist', 'excerpt': 'The full-time job is based in the Oxford School District’s central office. Applicants can find it under job ID 4015 on the district’s employment site.', 'body': '<p>The Oxford School District is hiring a full-time communications specialist for its central office. The district lists an hourly pay range of $25.03 to $33.73.</p>\n<p>The specialist will photograph and film school events, write news releases and help the district share information during emergencies. The job also involves training school social media teams.</p>\n<p>Applicants need a bachelor’s degree from an accredited college or university in communications, public relations, journalism, marketing or education. The district also requires experience in public, community, media or government relations or in legislative work.</p>\n<p>The district posted the position Dec. 8, 2026. Applicants can visit <a href="https://www.oxfordsd.org/jobs">www.oxfordsd.org/jobs</a>, select Vacancies / Apply Now and look for <a href="https://www.applitrack.com/oxfordk12/onlineapp/JobPostings/view.asp?embed=1&amp;AppliTrackJobId=4015">job ID 4015</a> under District Support Staff.</p>'}


def corrected():
    r = client.session.get(client._api_url("posts/6053"), params={"context":"edit"},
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
    require("1676320584534022" in raw and "Communications Specialist" in raw, "The announcement changed")
    marker = "<p><em>Source:"
    require(raw.count(marker) == 1 and raw.count("<p>") == 3, "Inspect source markup")
    return dict(title=copy["headline"],excerpt=copy["excerpt"],
                content=copy["body"]+"\n"+raw[raw.index(marker):])


data = corrected()
print("Verified article 6053, text fingerprints, metadata and reviewed revision")
if os.environ["APPLY_UPDATE"] == "true":
    require(corrected() == data,"Stop on concurrent changes")
    response = client.session.post(client._api_url("posts/6053"),json=data,timeout=25,allow_redirects=False)
    require(response.status_code==200,"Reconcile result before retry")
    current = response.json()
    require(current["link"] == expected["link"] and current["status"] == "publish"
            and current["featured_media"]==6052 and "4015" in current["content"]["raw"] and "$33.73" in current["content"]["raw"],
            "Inspect public article")
    print("Updated published post 6053")
