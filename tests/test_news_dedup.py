"""Offline tests. Run with python -m unittest discover -s tests."""

import json
import unittest

import bot
from news_dedup import digest, legacy_title

NOW = bot.date("2026-12-25T09:00:00+09:00")
NEWS = "Googleニュース"


def article(title, slug, name=NEWS, src="報道社", at=NOW):
    return dict(
        title=title, name=name, src=src, date=at, url="https://example.org/" + slug
    )


def simulate(rows, state=None, now=NOW):
    if state is None:
        state = {}
    output = []
    bot.deliver(bot.plan(rows, state, now), state, now, output.append, lambda s: None)
    return [x["embeds"][0]["url"] for x in output]


class DedupTests(unittest.TestCase):
    def test_lawson_priority_and_next_run(self):
        press = article(
            "ぶいすぽっ！12月29日からローソンキャンペーンを開始", "press", "Brave group"
        )
        article1 = article(
            "ぶいすぽっ！ローソンとのコラボが決定！限定グッズ登場", "relay"
        )
        article2 = article(
            "ぶいすぽっ! × ローソン 12月29日よりクリアシート配布",
            "story",
            at=NOW + bot.timedelta(days=1),
        )
        state = {}
        self.assertEqual(simulate([article1, press], state), [press["url"]])
        self.assertFalse(
            simulate([article2], json.loads(json.dumps(state)), article2["date"])
        )

    def test_reprints_and_gallery(self):
        headline = "ぶいすぽっ！蝶屋はなびと甘結もかの限定フィギュア登場"
        rows = [
            article(headline + suffix, str(n), src=src)
            for n, (suffix, src) in enumerate(
                [
                    (" 2ページ目 - インサイド", "インサイド"),
                    ("（インサイド） - Yahoo!ニュース", "Yahoo!ニュース"),
                    (" 1枚目の写真・画像 - メディア", "メディア"),
                    (" - インサイド", "インサイド"),
                ]
            )
        ]
        self.assertEqual(simulate(rows), [rows[3]["url"]])

    def test_birthday_and_different_members(self):
        shop = article("一ノ瀬うるは 誕生日記念2026", "shop", bot.SHOP)
        story = article(
            "ぶいすぽっ！一ノ瀬うるはの誕生日記念グッズ2026が受注販売中", "story"
        )
        other = article("ぶいすぽっ！胡桃のあの誕生日グッズ販売", "other")
        self.assertEqual(simulate([story, shop, other]), [shop["url"], other["url"]])

    def test_rounds_and_dates(self):
        a = "ぶいすぽっ！×スト6 オンラインくじ第1弾"
        rows = [
            article(t, str(n))
            for n, t in enumerate(
                [
                    a + "12月29日登場",
                    a + "12月30日発売",
                    a.replace("1弾", "2弾"),
                    a + "延期",
                    a + "販売開始",
                    a + "再販",
                    a + "中止",
                    a + "追加グッズ",
                ]
            )
        ]
        self.assertEqual(len(simulate(rows)), len(rows))

    def test_window(self):
        state = {}
        first = article("ぶいすぽっ！ローソンとのコラボが決定", "a")
        later = article(
            "ぶいすぽっ！ローソンキャンペーンのグッズ発表",
            "b",
            at=NOW + bot.timedelta(days=5),
        )
        simulate([first], state)
        self.assertEqual(len(simulate([later], state, later["date"])), 1)

    def test_similar_headline(self):
        t = "ぶいすぽっ！秋葉原限定オリジナルグッズと展示会イベントの開催が決定"
        self.assertEqual(
            len(simulate([article(t, "a"), article(t + "しました", "b")])), 1
        )

    def test_video_and_product_variants(self):
        rows = [
            article("新衣装お披露目", str(n), name)
            for n, name in enumerate(["胡桃のあ", "花芽すみれ", bot.YT])
        ]
        rows += [article("記念グッズ " + v, v, bot.SHOP) for v in ["A", "B"]]
        self.assertEqual(len(simulate(rows)), 5)

    def test_reminders_not_suppressed(self):
        i = article("一ノ瀬うるは 誕生日記念2026", "product", bot.SHOP)
        url = i.pop("url")
        i.update(
            date=NOW.isoformat(),
            end=(NOW + bot.timedelta(days=7)).isoformat(),
            checked=NOW.isoformat(),
        )
        state = {"products": {url: i}, "seen": {digest(url): NOW.isoformat()}}
        self.assertEqual(simulate([], state), [url])
        self.assertFalse(simulate([], state))
        later = NOW + bot.timedelta(days=6)
        i["checked"] = later.isoformat()
        self.assertEqual(simulate([], state, later), [url])

    def test_existing_history_even_if_seen_row_is_last(self):
        old = article(
            "ぶいすぽっ！×スト6 オンラインくじ第1弾（インサイド） - Yahoo!ニュース",
            "newlink",
            src="Yahoo!ニュース",
        )
        state = {"seen": {legacy_title(old): NOW.isoformat()}}
        new = article("ぶいすぽっ！ストリートファイター6 コラボくじ第1弾登場", "other")
        self.assertFalse(simulate([new, old], state))
        self.assertFalse(simulate([new], state))

    def test_post_error_is_retryable(self):
        state = {}
        row = article("ぶいすぽっ！スト6コラボくじ発売", "news")

        def fail(body):
            raise RuntimeError("test")

        with self.assertRaises(RuntimeError):
            bot.deliver(bot.plan([row], state, NOW), state, NOW, fail, lambda s: None)
        self.assertEqual(simulate([row], state), [row["url"]])

    def test_tracking_params(self):
        rows = [
            article("ぶいすぽっ！新規グッズ発売", "p?id=1&utm_source=site"),
            article("ぶいすぽっ！商品情報イベント", "p?id=1#top"),
            article("ぶいすぽっ！新商品全種の予約開始", "p?id=2"),
        ]
        self.assertEqual(len(simulate(rows)), 2)

    def test_en_filtered(self):
        self.assertFalse(
            simulate([article("美暮ナリン 誕生日記念2026", "en", bot.SHOP)])
        )
