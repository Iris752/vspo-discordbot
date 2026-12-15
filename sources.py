import json, re, time, urllib.request, urllib.parse
from urllib.error import HTTPError
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from lxml import etree, html

JST = timezone(timedelta(hours=9))
MEMBERS = json.loads(
    Path(__file__).with_name("channels.json").read_text(encoding="utf8")
)
SHOP = "公式ストア"
OFF = "公式ニュース"
YT = "公式YouTube"
SOURCES = {
    OFF: "https://vspo.jp/news/",
    SHOP: "https://store.vspo.jp/collections/all.atom",
    "ストア告知": "https://store.vspo.jp/blogs/information.atom",
    "Brave group": "https://prtimes.jp/companyrdf.php?company_id=44525",
    "PR TIMES": "https://prtimes.jp/index.rdf",
    "Googleニュース": "https://news.google.com/rss/search?q="
    + urllib.parse.quote("ぶいすぽ")
    + "&hl=ja&gl=JP&ceid=JP:ja",
}
for name, cid in {YT: "UCuI5XaO-6VkOEhHao6ij7JA", **MEMBERS}.items():
    SOURCES[name] = "https://www.youtube.com/feeds/videos.xml?channel_id=" + cid


def get(url):
    req = urllib.request.Request(
        url, headers={"User-Agent": "VSPO-Information/1.0 (Discord feed reader)"}
    )
    with urllib.request.urlopen(req, timeout=18) as r:
        data = r.read(5000001)
        if len(data) > 5000000:
            raise ValueError("oversize")
        return data


def date(s):
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        dt = parsedate_to_datetime(s)
    return (dt if dt.tzinfo else dt.replace(tzinfo=JST)).astimezone(JST)


def deadline(data):
    page = html.fromstring(data.decode())
    for s in page.xpath("//p/text()"):
        m = re.search(
            r"販売期間\s*[:：].*?[〜～~]\s*(\d{4})年(\d+)月(\d+)日\s*(\d+)時(\d+)分", s
        )
        if m:
            return datetime(*map(int, m.groups()), tzinfo=JST)


def parse(name, data):
    def row(title, url, dt, img="", src=""):
        return dict(
            name=name,
            title=" ".join(title.split()),
            url=url.strip(),
            date=date(dt),
            img=img,
            src=src or name,
        )

    if name == OFF:
        for e in html.fromstring(data.decode()).xpath('//li[@class="news__item"]'):
            yield row(
                e.findtext('.//p[@class="news__title"]'),
                e.find(".//a").get("href"),
                e.find(".//time").get("datetime"),
                e.xpath("string(.//img/@src)"),
            )
        return
    root = etree.fromstring(
        data, etree.XMLParser(resolve_entities=False, no_network=True)
    )
    for e in root.iter("{*}entry", "{*}item"):

        def field(key):
            return (e.findtext("{*}" + key) or "").strip()

        link = e.find("{*}link")
        if link is None:
            continue
        url = link.get("href") or link.text
        dt = field("published") or field("pubDate") or field("date")
        if not (dt and url and field("title")):
            continue
        img = e.find(".//{*}thumbnail")
        img = img.get("url", "") if img is not None else ""
        if name == SHOP and field("summary"):
            img = html.fromstring(field("summary")).xpath("string(.//img/@src)")
        yield dict(
            row(field("title"), url, dt, img, field("source")),
            tags=(
                [t.text for t in e.findall("{*}tag") if t.text] if name == SHOP else []
            ),
            limited=any(t.text == "終了日指定あり" for t in e.findall("{*}tag")),
        )


def read(name):
    url = SOURCES[name]
    try:
        data = get(url)
    except HTTPError as exc:
        if name != "Googleニュース" or exc.code != 429:
            raise
        # One bounded retry. If the server asks for more time, defer to the next run.
        wait = exc.headers.get("Retry-After", "30").strip()
        if wait.isdecimal():
            seconds = int(wait)
        else:
            try:
                seconds = parsedate_to_datetime(wait).timestamp() - time.time() + 1
            except (ValueError, TypeError, OverflowError):
                raise exc from None
        if seconds > 60:
            raise
        exc.close()
        delay = max(10, seconds)
        print(f"::notice::Googleニュース HTTP 429 — {delay:.1f} 秒後に1回だけ再試行")
        time.sleep(delay)
        data = get(url)
    rows = list(parse(name, data))
    if not rows:
        raise ValueError("no entries")
    return rows
