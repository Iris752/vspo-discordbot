"""Cross-publisher matching for VSPO news. No network or model dependencies."""

import hashlib
import re
import unicodedata
from datetime import timedelta
from urllib.parse import unquote_plus, urlsplit, urlunsplit

from sources import MEMBERS, SHOP, YT, date

PAGE = re.compile(
    r"\s*(?:\d+枚目の(?:写真|画像)(?:[・/](?:画像|写真))?|"
    r"(?:画像|写真)\s*\d+\s*/\s*\d+|\d+ページ目|"
    r"\(\d+\s*/\s*\d+(?:ページ)?\))\s*$"
)
# Follow-ups must not be swallowed by a common campaign or a similar headline.
UPDATE = re.compile(
    r"再販|再入荷|再受注|完売|売り切れ|中止|延期|変更|訂正|修正|お詫び|謝罪|"
    r"不具合|誤表記|締切|延長|終了|追加|当選|発送|交換|返金|続報|第\d+報|"
    r"障害|復旧|販売開始|予約開始|受付開始|本日より|本日から|現地レポ|事後通販"
)
PARTNERS = (
    "ローソン",
    "セブンイレブン",
    "ファミリーマート",
    "サンリオ",
    "スト6",
    "アニメイト",
    "ダーツライブ",
    "gigo",
    "タイトー",
    "ドンキホーテ",
)
EVENTS = (
    ("くじ", "くじ"),
    ("カフェ", "コラボカフェ"),
    ("ポップアップ", "ポップアップ|popup"),
    ("スタンプラリー", "スタンプラリー"),
    ("フィギュア", "フィギュア"),
    ("フェア", "コラボ|キャンペーン|フェア|クリアシート|タイアップ"),
)
MEDIA = re.compile(
    r"\s*\((?:インサイド|game watch|電撃オンライン|ファミ通(?:\.com)?|"
    r"fistbump|gamer|saiga nak|pr times|アニメ!アニメ!)\)$"
)
WINDOW = timedelta(hours=96)
RETENTION = timedelta(days=8)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def normalize(value):
    return unicodedata.normalize("NFKC", value).lower().strip()


def headline(row):
    text = normalize(row["title"])
    src = normalize(row.get("src", ""))
    if row["name"] == "Googleニュース":
        # RSS ends with " - publisher". Keep separators inside the headline.
        if src and text.endswith(" - " + src):
            text = text[: -len(src) - 3]
        elif " - " in text:
            text = text.rsplit(" - ", 1)[0]
        if "yahoo!" in src and not UPDATE.search(text):
            text = re.sub(r"\s+\([^()0-9]{1,30}\)$", "", text)
    text = PAGE.sub("", MEDIA.sub("", text))
    text = re.sub(r"ストリートファイター\s*6", "スト6", text)
    text = re.sub(r"\s+", "", text).replace("ぶいすぽっ", "ぶいすぽ")
    return text.replace("lawson", "ローソン").replace("ファミマ", "ファミリーマート")


def priority(row):
    # Stable ties retain the feed's ordering. Direct sources beat syndication.
    name, src = row["name"], row.get("src", "")
    if name != "Googleニュース":
        return 0
    title = normalize(row["title"]).rsplit(" - ", 1)[0]
    if PAGE.search(title):
        return 4
    if "yahoo!" in normalize(src):
        return 3
    return 1 if normalize(src) == "pr times" else 2


def legacy_title(row):
    # Old relays can acquire a different RSS URL. Reconstruct the old title
    # digest, but never seed from the old broad partner-only keys.
    text = normalize(row["title"])
    if " | " in text or text.count(" - ") > 1:
        return None  # The old truncation can erase a round or a correction.
    text = text.split(" - ")[0]
    text = re.sub("ストリートファイター *6", "スト6", text)
    return digest(re.sub(r"[^\w]", "", text))


def keys(row):
    """Keep existing URL digests readable, including the separate reminder IDs."""
    url = row["url"]
    ids = [digest(url)]
    if row["name"] in MEMBERS or row["name"] in (SHOP, YT):
        return ids
    try:
        u = urlsplit(url)
    except ValueError:
        return ids
    query = "&".join(
        part
        for part in u.query.split("&")
        if not re.match(r"^(?:utm_\w+|gclid|fbclid|ved|oc)=", unquote_plus(part), re.I)
    )
    clean_url = urlunsplit((u.scheme, u.netloc.lower(), u.path, query, ""))
    if clean_url != url:
        ids.append(digest(clean_url))
    title = re.sub(r"[^\w]", "", headline(row))
    if len(title) >= 10:
        ids.append(digest(title))
    return ids


def topic(text, people, shop):
    # Only merge the primary store listing, never its individual SKUs or videos.
    if len(people) == 1:
        person = people[0]
        anniversary = re.search(r"誕生日|生誕|birthday|\d+周年", text)
        goods = re.search(r"グッズ|記念セット", text)
        if shop:
            goods = re.fullmatch(
                re.escape(person) + r"(?:誕生日|\d+周年)記念(?:グッズ)?\d{4}", text
            )
        if (
            anniversary
            and goods
            and not re.search("カフェ|フィギュア|くじ|コラボ|ポップアップ", text)
        ):
            kind = anniversary[0] if "周年" in anniversary[0] else "birthday"
            return "goods/" + person + "/" + kind
    if shop or "ぶいすぽ" not in text:
        return ""
    partners = [p for p in PARTNERS if p in text]
    if not partners:
        # Unknown brands are accepted only with explicit collaboration syntax.
        partner = re.search(
            r"ぶいすぽ!?[」』]?[×x][「『]([^」』]{2,32})[」』]|"
            r"[「『]([^」』]{2,32})[」』][×x][「『]?ぶいすぽ",
            text,
        )
        if partner:
            partners = [partner[1] or partner[2]]
    if len(partners) == 1:
        for kind, pattern in EVENTS:
            if re.search(pattern, text):
                return partners[0] + "/" + kind
    return ""


def signature(row):
    name = row["name"]
    if name in MEMBERS or name == YT:
        return None
    text = headline(row)
    if UPDATE.search(text):
        return None  # Exact URL and cleaned title matching still apply.
    people = sorted(m for m in MEMBERS if m in text)
    group = topic(text, people, name == SHOP)
    if name == SHOP and not group:
        return None
    # Remove generic branding for near-duplicate comparison. Keep only hashes
    # in the public state file, including for the character trigrams.
    core = re.sub(r"[^\w]", "", text.replace("ぶいすぽ", ""))
    grams = sorted(
        {digest(core[n : n + 3])[:8] for n in range(min(len(core), 180) - 2)}
    )
    dates = sorted(
        {
            f"{int(m)}/{int(d)}"
            for m, d in re.findall(
                r"(?<!\d)(\d{1,2})(?:月|/)(\d{1,2})(?:日|(?!\d))", text
            )
        }
    )
    return {
        "published": row["date"].isoformat(),
        "group": digest(group) if group else "",
        "rounds": sorted(
            set(re.findall(r"第[0-9一二三四五六七八九十]+[弾回期]|\d+周年", text))
        ),
        "years": (
            sorted(set(re.findall(r"(?<!\d)20\d{2}(?!\d)", text)))
            if group.startswith("goods/")
            else []
        ),
        "volumes": sorted(set(re.findall(r"vol\.?([0-9]+)", text))),
        "dates": [] if group.startswith("goods/") else dates,
        "people": [digest(p)[:12] for p in people],
        "numbers": re.findall(r"\d+", text),
        "grams": grams,
    }


def same_story(a, b):
    if abs(date(a["published"]) - date(b["published"])) > WINDOW:
        return False
    if a["rounds"] != b["rounds"]:
        return False
    if a["group"] and b["group"] and a["group"] != b["group"]:
        return False
    for field in ("dates", "volumes", "years"):
        if a[field] and b[field] and not set(a[field]).intersection(b[field]):
            return False
    if a["group"] and a["group"] == b["group"]:
        if a["people"] and b["people"] and set(a["people"]).isdisjoint(b["people"]):
            return False
        return True
    # Require strong textual overlap and matching names/numbers for unknown topics.
    if a["people"] != b["people"] or a["numbers"] != b["numbers"]:
        return False
    x, y = set(a["grams"]), set(b["grams"])
    return min(len(x), len(y)) >= 16 and 2 * len(x & y) >= 0.82 * (len(x) + len(y))


def prepare(rows, state, now):
    """Recover recent context from matching old delivery hashes before ranking."""
    recent = state.setdefault("recent_news", {})
    for key in list(recent):
        if now - date(recent[key]["published"]) > RETENTION:
            del recent[key]
    seen = state.get("seen", {})
    for row in rows:
        if not now - RETENTION <= row["date"] <= now:
            continue
        ids = keys(row)
        if ids[0] in recent or row["name"] == YT or row["name"] in MEMBERS:
            continue
        stamp = seen.get(ids[0])
        if not stamp and row["name"] != SHOP:
            stamp = seen.get(legacy_title(row))
        if stamp and now - date(stamp) < RETENTION:
            for key in ids:
                seen.setdefault(key, stamp)
            story = signature(row)
            if story:
                recent[ids[0]] = story
    return sorted(rows, key=priority)
