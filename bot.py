"""ぶいすぽっ！ Information • default mode never posts or writes delivery state."""

import argparse, hashlib, json, os, re, time, unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib import request, error
from sources import (
    SOURCES,
    MEMBERS,
    SHOP,
    OFF,
    YT,
    JST,
    date,
    datetime,
    timedelta,
    read,
    deadline,
    get,
)

STATE = Path("state.json")
COLORS = {
    "重要": 0xE04552,
    "公式": 0x4276DE,
    "グッズ": 0x1BA676,
    "イベント": 0x875ED6,
    "コラボ": 0xEF852C,
    "記念": 0xE4619B,
    "音楽": 0x21A6C7,
    "販売締切": 0xE1AC16,
}
RULES = [
    (
        "重要",
        r"活動(?:休止|再開|終了|復帰)|卒業のお知らせ|契約解除|大切な(?:お知らせ|ご報告)|重要|復帰配信|休養|重大発表|重大告知|緊急告知",
    ),
    ("記念", r"生誕祭|誕生日|周年|記念ライブ|birthday|anniversary"),
    (
        "音楽",
        r"歌ってみた|オリジナル(?:楽曲|曲|ソング)|新曲|music video|\bmv\b|\bcover\b|歌唱動画",
    ),
    (
        "イベント",
        r"お披露目|新衣装|3dライブ|ワンマン|ライブ開催|チケット|イベント|出展|ポップアップ|popup|フェス|握手会|ファンミ|大会開催|カウントダウン|デビュー|初配信|新メンバー",
    ),
    ("コラボ", r"コラボ|タイアップ|アンバサダー|スポンサー|キャンペーン"),
    (
        "グッズ",
        r"グッズ|フィギュア|ボイス|くじ|再販|受注|発売|販売開始|予約開始|アクスタ|ぬいぐるみ|vspo! ?gear",
    ),
]


def norm(t):
    return unicodedata.normalize("NFKC", t).lower()


EN_NAMES = (
    "青月レミア",
    "黒刃アリヤ",
    "地崎ジラ",
    "美暮ナリン",
    "ソラリリコ",
    "涼上エリス",
    "梅園ジュノ",
    "remiaaotsuki",
    "aryakuroha",
    "jirajisaki",
    "narinmikure",
    "rikosolari",
    "erissuzukami",
    "junoumezono",
)


def en_only(item):
    # Keep JP members' own uploads and explicitly mixed announcements.
    if item["name"] in MEMBERS:
        return False
    text = norm(" ".join([item["title"], *item.get("tags", [])]))
    compact = re.sub(r"[\s・_!-]+", "", text)
    if any(name in compact for name in MEMBERS) or re.search(
        r"(?:vspo|ぶいすぽっ?)!?\s*jp(?![a-z])|日本(?:勢|組|メンバー)|日英合同|(?:en\s*[×&+/]\s*jp|jp\s*[×&+/]\s*en)(?![a-z])", text
    ):
        return False
    return any(name in compact for name in EN_NAMES) or bool(
        re.search(r"(?:vspo|ぶいすぽっ?)[!\s_-]*en(?:glish)?(?![a-z])", text)
    )


def category(i):
    if en_only(i):
        return
    n, t = i["name"], norm(i["title"])
    if n == SHOP:
        if "抽選応募ページ" in t:
            return
        return "グッズ"
    if n in MEMBERS:
        if re.search("切り抜き|同時視聴|振り返り|感想会|反省会|練習|ミラー配信", t):
            return
        if not re.search(
            r"お知らせ|告知|発表|お披露目|新衣装|誕生日|周年|生誕祭|活動休止|活動再開|復帰配信|初配信|歌ってみた|新曲|オリジナル(?:楽曲|曲|ソング)|3dライブ|ワンマン|グッズ発売|\b(?:mv|cover|birthday|anniversary)\b|music video",
            t,
        ):
            return
    elif n not in (OFF, YT, "ストア告知"):
        compact = re.sub(r"\s", "", t)
        if not ("ぶいすぽ" in t or "vspo!" in t or any(m in compact for m in MEMBERS)):
            return
        if re.search(
            "切り抜き|まとめサイト|炎上|前世|中の人|憶測|噂|ランキング|実況まとめ", t
        ):
            return
    for label, rule in RULES:
        if re.search(rule, t):
            return label
    if n in (OFF, YT, "ストア告知") or n in MEMBERS:
        return "公式"


def keys(i):
    t = norm(i["title"]).split(" - ")[0].split(" | ")[0]
    t = re.sub("ストリートファイター *6", "スト6", t)
    # Keep product variants and different creators' videos separate.
    values = [i["url"]]
    if i["name"] not in MEMBERS and i["name"] not in (SHOP, YT):
        values.append(re.sub(r"[^\w]", "", t))
        rounds = re.findall(r"第\s*([0-9一二三四五六七八九十]+)\s*弾", t)
        if "ぶいすぽ" in t and not re.search(
            r"再販|締切|終了|開始|延期|変更|追加|中止|訂正|お詫び|不具合|当選|発送", t
        ):
            for partner in (
                "スト6",
                "サンリオ",
                "ローソン",
                "ファミリーマート",
                "アニメイト",
                "ダーツライブ",
            ):
                for event in ("くじ", "コラボカフェ", "ポップアップ", "スタンプラリー"):
                    if partner in t and event in t:
                        if not rounds:
                            values.append("ぶいすぽ" + partner + event)
                        elif event == "くじ" and len(set(rounds)) == 1:
                            # A prize reveal can reach multiple publishers on the same day.
                            # Keep different rounds, corrections and later updates separate.
                            values.append(
                                f"ぶいすぽ{partner}{event}第{rounds[0]}弾/{i['date'].date()}"
                            )
    return [hashlib.sha256(v.encode()).hexdigest() for v in values if v]


def payload(i, label, end=None):
    title = i["title"]
    if label == "販売締切":
        title = "まもなく販売終了｜" + title
    embed = dict(
        title=title[:250],
        url=i["url"],
        color=COLORS[label],
        author={"name": "ぶいすぽっ！ Information  /  " + label},
        footer={
            "text": i["src"][:100]
            + " ｜ 掲載 "
            + i["date"].strftime(
                "%Y/%m/%d %H:%M JST" if i["name"] != OFF else "%Y/%m/%d"
            )
        },
    )
    if end:
        embed["description"] = (
            "販売終了予定　"
            + end.strftime("%Y/%m/%d %H:%M JST")
            + "\n最新の販売条件は商品ページをご確認ください。"
        )
    if i.get("img", "").startswith("https://"):
        embed["thumbnail"] = {"url": i["img"]}
    return {
        "username": "ぶいすぽっ！ Information",
        "allowed_mentions": {"parse": []},
        "embeds": [embed],
    }


def send(url, body):
    req = request.Request(
        url + "?wait=true",
        data=json.dumps(body).encode(),
        headers={
            "Content-Type": "application/json",
            "User-Agent": "DiscordBot (https://github.com/, 1.0)",
        },
    )
    for attempt in range(3):
        try:
            with request.urlopen(req, timeout=20) as r:
                if r.status not in (200, 204):
                    raise RuntimeError("unexpected response")
                return
        except error.HTTPError as e:
            if e.code != 429 or attempt == 2:
                raise RuntimeError("Discord HTTP " + str(e.code)) from None
            time.sleep(min(60, float(json.load(e)["retry_after"]) + 0.25))


def save(state):
    temp = STATE.with_suffix(".tmp")
    temp.write_text(
        json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf8",
    )
    temp.replace(STATE)


def scan(name):
    try:
        return read(name)
    except Exception as exc:
        print("::warning::取得失敗", name, type(exc).__name__, getattr(exc, "code", ""))
        return []


def product(url):
    try:
        return deadline(get(url)), True
    except Exception:
        print("::warning::販売期限の取得失敗", url)
        return None, False


def refresh(rows, state, now):
    cache = state.setdefault("products", {})
    targets = {}
    for i in rows:
        if (
            i["name"] == SHOP
            and i.get("limited")
            and category(i)
            and now - timedelta(days=60) <= i["date"] <= now
            and re.fullmatch(r"https://store\.vspo\.jp/products/[\w-]+", i["url"])
        ):
            targets[i["url"]] = {k: i[k] for k in ("title", "img", "src", "name")}
            targets[i["url"]]["date"] = i["date"].isoformat()
    excluded = {i["url"] for i in rows if i["name"] == SHOP and en_only(i)}
    for url, v in list(cache.items()):
        if url in excluded or en_only(v):
            del cache[url]
            continue
        if now - date(v["date"]) > timedelta(days=90) or (
            v["end"] and date(v["end"]) < now - timedelta(days=2)
        ):
            if url not in targets:
                del cache[url]
        elif v["end"] and date(v["end"]) > now:
            targets.setdefault(url, v)
    todo = [
        u
        for u in targets
        if u not in cache
        or (
            now - date(cache[u]["checked"]) >= timedelta(hours=12)
            and (not cache[u]["end"] or date(cache[u]["end"]) > now)
        )
    ]
    with ThreadPoolExecutor(3) as pool:
        for u, (end, ok) in zip(todo, pool.map(product, todo)):
            if ok:
                cache[u] = dict(
                    targets[u],
                    checked=now.isoformat(),
                    end=end.isoformat() if end else "",
                )
                if not end:
                    print("::warning::期限の表記を確認できません", u)
    return cache


def plan(rows, state, now):
    cache = state.get("products", {})
    for url, v in cache.items():
        if en_only(v):
            continue
        if not v["end"] or now - date(v["checked"]) > timedelta(hours=24):
            continue
        end = date(v["end"])
        left = (end - timedelta(seconds=1)).date() - now.date()
        if left.days in (7, 1) and end > now:
            i = dict(v, url=url, date=date(v["date"]))
            body = payload(i, "販売締切", end)
            body["embeds"][0]["title"] = (
                ("明日まで" if left.days == 1 else "終了7日前")
                + "｜"
                + v["title"][:230]
            )
            yield keys(dict(i, url=url + "#" + v["end"] + str(left.days))), body
    for i in rows:
        if not (
            now - timedelta(hours=72) <= i["date"] <= now
            and i["url"].startswith("https://")
            and len(i["url"]) <= 2048
        ):
            continue
        label = category(i)
        end = cache.get(i["url"], {}).get("end")
        if label and (not end or date(end) > now):
            yield keys(i), payload(i, label, date(end) if end else None)


def deliver(queue, state, now, post, commit, limit=10):
    seen = state.setdefault("seen", {})
    count = 0
    for ids, body in queue:
        if any(k in seen and now - date(seen[k]) < timedelta(days=30) for k in ids):
            continue
        if count >= limit:
            print("上限到達。残りは次回の再取得対象です。")
            break
        post(body)
        seen.update({k: now.isoformat() for k in ids})
        commit(state)
        count += 1
    return count


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--send", action="store_true")
    args = parser.parse_args()
    hook = os.getenv("DISCORD_WEBHOOK_URL", "").strip()
    if args.send and not re.fullmatch(
        r"https://discord\.com/api/webhooks/\d+/[\w.-]+", hook
    ):
        raise SystemExit("DISCORD_WEBHOOK_URL を確認してください")
    now = datetime.now(JST).replace(microsecond=0)
    state = json.loads(STATE.read_text(encoding="utf8")) if STATE.exists() else {}
    state["seen"] = {
        k: v
        for k, v in state.get("seen", {}).items()
        if now - date(v) < timedelta(days=60)
    }
    with ThreadPoolExecutor(5) as pool:
        results = dict(zip(SOURCES, pool.map(scan, SOURCES)))
    rows = [r for batch in results.values() for r in batch]
    report = [
        f"{now.isoformat()} ｜ 取得成功 {sum(bool(v) for v in results.values())}/{len(results)} ｜ 総数 {len(rows)}",
        "取得元 | 取得 | 72時間以内 | 選別後（統合前）",
    ]
    for name, batch in results.items():
        recent = [i for i in batch if now - timedelta(hours=72) <= i["date"] <= now]
        report.append(
            f"{name} | {len(batch)} | {len(recent)} | {sum(bool(category(i)) for i in recent)}"
        )
    print("\n".join(report))
    if not rows:
        raise SystemExit("全取得先で失敗")
    refresh(rows, state, now)
    previews = []

    def post(body):
        e = body["embeds"][0]
        print("送信" if args.send else "候補", e["author"]["name"], e["title"])
        if args.send:
            send(hook, body)
            time.sleep(1)
        previews.append(body)

    if args.send:
        save(state)
    count = deliver(
        plan(rows, state, now), state, now, post, save if args.send else lambda s: None
    )
    print("通知件数" if args.send else "プレビュー件数", count)
    if not args.send:
        Path("preview.json").write_text(
            json.dumps(previews, ensure_ascii=False, indent=2), encoding="utf8"
        )
        Path("report.txt").write_text(
            "\n".join(report) + f"\n通知候補 {count} 件\n", encoding="utf8"
        )
    if (
        not results[OFF]
        or not results[SHOP]
        or sum(bool(v) for v in results.values()) < len(results) * 0.8
    ):
        raise SystemExit("主要取得先または多数の取得先で失敗。ログを確認してください。")


if __name__ == "__main__":
    main()
