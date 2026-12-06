"""Offline checks: one recorded 8-K alerts once, then stays quiet."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import httpx

from mstrwatch.chain import (
    SATS,
    classify_transactions,
    normalize_addresses,
    valid_address,
)
from mstrwatch.chain import WatchedAddress
from mstrwatch.config import load_config
from mstrwatch.edgar import Filing, describe_filing, parse_atom, parse_submissions, plan_new_filings, primary_name_from_index
from mstrwatch.http_client import HttpClient
from mstrwatch.news import NewsItem, canonical_url, parse_rss, select_alerts
from mstrwatch.notify import Alert, Notifier
from mstrwatch.press import parse_press_links, press_blocked
from mstrwatch.service import Service, run_simulation
from mstrwatch.state import State
from mstrwatch.summarize import extract_facts, million_usd_zh
from mstrwatch.textutil import html_to_text
from mstrwatch.xposts import XPost, parse_feed, parse_syndication

ROOT = Path(__file__).resolve().parents[1]
ADDR = "bc1qw508d6qejxtdg4y5r3zarvary0c5xw7kv8f3t4"


class Recording:
    def __init__(self) -> None:
        self.alerts: list[Alert] = []

    def send(self, alert: Alert) -> None:
        self.alerts.append(alert)


def service(root: Path, state: State, notifier) -> Service:
    cfg = load_config(ROOT / "config.example.yaml")
    client = HttpClient(5, 1, "test", "test")
    return Service(root, cfg, state, notifier, client)


class SummarizeTests(unittest.TestCase):
    def test_recorded_excerpt_matches_november_8k(self) -> None:
        facts = extract_facts((ROOT / "fixtures" / "recorded-8k-excerpt.txt").read_text(encoding="utf-8"))
        self.assertEqual(facts.btc_bought, "1,195")
        self.assertEqual(facts.btc_held, "852,500")
        self.assertEqual(facts.avg_cost, "75,424")
        self.assertEqual(facts.strc_shares, "2,316,243")
        self.assertEqual(facts.strc_million, "227.1")
        self.assertEqual(facts.usd_reserve, "3.71")
        self.assertEqual(facts.usd_cash, "810.6")
        self.assertEqual(facts.period_end, "2026-11-29")
        self.assertEqual(million_usd_zh("71.5"), "7,150 万美元")
        self.assertEqual(million_usd_zh("227.1"), "2.271 亿美元")

    def test_sale_and_missed_buyback_are_flagged(self) -> None:
        text = (
            "BTC Purchased (1) Aggregate Purchase Price (in millions) (2) Average Purchase Price (2) "
            "Aggregate BTC Holdings Aggregate Purchase Price (in billions) (2) Average Purchase Price (2) "
            "0 $ 0 $ 0 100 $ 1 $ 70,000 "
            "Shares Repurchased STRC Stock (1) - $ - "
            "The company sold 12 bitcoins during the quarter."
        )
        filing = Filing(accession="0000000000-26-000001", form="8-K", filed="2026-11-30", url="https://www.sec.gov/x")
        title, body, _short, important = describe_filing(filing, text, reserve_warn_million=100, drill=False)
        self.assertTrue(important)
        self.assertIn("出售", body)
        self.assertIn("未回购 STRC", title)


class EdgarTests(unittest.TestCase):
    def test_parse_recorded_atom(self) -> None:
        filings = parse_atom((ROOT / "fixtures" / "recorded-8k-atom.xml").read_text(encoding="utf-8"))
        self.assertEqual(len(filings), 1)
        self.assertEqual(filings[0].accession, "0001193125-26-480940")
        self.assertEqual(filings[0].form, "8-K")
        self.assertIn("480940", filings[0].url)
        self.assertIn("7.01", filings[0].items)

    def test_submissions_keep_material_forms(self) -> None:
        payload = {
            "cik": "0001050446",
            "filings": {
                "recent": {
                    "accessionNumber": ["0001193125-26-000111", "0001193125-26-000222"],
                    "form": ["8-K", "4"],
                    "filingDate": ["2026-11-30", "2026-11-30"],
                    "primaryDocument": ["mstr.htm", "ownership.xml"],
                    "items": ["7.01,8.01", ""],
                    "acceptanceDateTime": ["2026-11-30T08:00:14-05:00", ""],
                }
            },
        }
        found = parse_submissions(payload, {"8-K", "10-Q"})
        self.assertEqual([item.form for item in found], ["8-K"])
        self.assertEqual(found[0].primary_document, "mstr.htm")

    def test_seed_then_one_alert(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = State(root / "state.json")
            notifier = Recording()
            app = service(root, state, notifier)
            old = Filing("0001193125-26-000001", "8-K", "2026-11-23", url="https://example.test/old")
            new = Filing("0001193125-26-000002", "8-K", "2026-11-30", url="https://example.test/new", items="items 8.01")
            self.assertEqual(app.poll_edgar(drill_filings=[old]), 0)
            self.assertEqual(len(notifier.alerts), 0)
            self.assertEqual(app.poll_edgar(drill_filings=[old, new], drill_text="no figures here"), 1)
            self.assertEqual(app.poll_edgar(drill_filings=[old, new], drill_text="no figures here"), 0)
            self.assertIn("2026-11-30", notifier.alerts[0].body)
            self.assertEqual(notifier.alerts[0].url, "https://example.test/new")
            self.assertIn("SEC", notifier.alerts[0].source)
            app.client.close()

    def test_json_seed_does_not_replay_old_forms(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state = State(Path(tmp) / "state.json")
            atom = [Filing("A", "8-K", "2026-11-30")]
            self.assertEqual(plan_new_filings(state, atom=atom, submissions=[], atom_ok=True, submissions_ok=False), [])
            again = plan_new_filings(
                state,
                atom=[Filing("A", "8-K", "2026-11-30"), Filing("B", "8-K", "2026-12-01")],
                submissions=[],
                atom_ok=True,
                submissions_ok=False,
            )
            self.assertEqual([item.accession for item in again], ["B"])
            older = [
                Filing("A", "8-K", "2026-11-30"),
                Filing("C", "10-Q", "2026-11-02"),
            ]
            self.assertEqual(
                plan_new_filings(state, atom=[], submissions=older, atom_ok=False, submissions_ok=True),
                [],
            )
            latest = plan_new_filings(
                state,
                atom=[],
                submissions=older + [Filing("D", "424B5", "2026-12-02")],
                atom_ok=False,
                submissions_ok=True,
            )
            self.assertEqual([item.accession for item in latest], ["D"])

    def test_index_html_picks_primary_name(self) -> None:
        html = '<a href="/x/0001-index.htm">index</a><a href="/x/mstr-20261130.htm">8-K</a>'
        self.assertEqual(primary_name_from_index(html), "mstr-20261130.htm")


class SimulateTests(unittest.TestCase):
    def test_recorded_feed_alerts_once(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = State(root / "simulate-state.json")
            log_path = root / "alerts.log"
            notifier = Notifier(load_config(ROOT / "config.example.yaml"), log_path, echo=False)
            first, second = run_simulation(ROOT, load_config(ROOT / "config.example.yaml"), state, notifier)
            self.assertEqual(first, 1)
            self.assertEqual(second, 0)
            text = log_path.read_text(encoding="utf-8")
            self.assertEqual(text.count("0001193125-26-480940"), 1)
            self.assertIn("【演练】", text)
            self.assertIn("1,195", text)
            self.assertIn("852,500", text)
            third, fourth = run_simulation(ROOT, load_config(ROOT / "config.example.yaml"), state, notifier)
            self.assertEqual(third, 0)
            self.assertEqual(fourth, 0)
            self.assertEqual(log_path.read_text(encoding="utf-8").count("0001193125-26-480940"), 1)


class NewsTests(unittest.TestCase):
    def test_bing_redirect_and_title_dedupe(self) -> None:
        url = canonical_url("https://www.bing.com/news/apiclick.aspx?url=https%3A%2F%2Fexample.com%2Fstory&utm_source=rss")
        self.assertEqual(url, "https://example.com/story")
        with tempfile.TemporaryDirectory() as tmp:
            state = State(Path(tmp) / "state.json")
            select_alerts([], state, source_key="news:必应新闻", company_terms=["STRC"], alert_terms=["死亡螺旋"], max_age_hours=36, max_alerts=5, now=1_000_000)
            first = NewsItem("必应新闻", "Short seller says STRC death spiral", url, None, "STRC death spiral 死亡螺旋", True)
            other = NewsItem("谷歌新闻", "Short seller says STRC death spiral", "https://news.google.com/rss/articles/abc", None, "STRC 死亡螺旋", True)
            noise = NewsItem("财联社电报", "谷歌股价创盘中新高", "https://www.cls.cn/detail/1", None, "谷歌股价创盘中新高", True)
            picked = select_alerts([first, noise], state, source_key="news:必应新闻", company_terms=["STRC", "MSTR"], alert_terms=["死亡螺旋", "death spiral"], max_age_hours=36, max_alerts=5, now=1_000_000)
            self.assertEqual(len(picked), 1)
            self.assertTrue(picked[0][1])
            from mstrwatch.news import remember_item

            remember_item(state, first)
            select_alerts([], state, source_key="news:谷歌新闻", company_terms=["STRC"], alert_terms=["死亡螺旋"], max_age_hours=36, max_alerts=5, now=1_000_000)
            again = select_alerts([other], state, source_key="news:谷歌新闻", company_terms=["STRC"], alert_terms=["死亡螺旋"], max_age_hours=36, max_alerts=5, now=1_000_000)
            self.assertEqual(again, [])

    def test_rss_parser(self) -> None:
        xml = """<?xml version="1.0"?><rss version="2.0"><channel><item>
        <title>Strategy Inc buys bitcoin</title><link>https://example.com/a?utm_source=x</link>
        <description>MSTR update</description><pubDate>Mon, 30 Nov 2026 06:04:00 GMT</pubDate>
        </item></channel></rss>"""
        items = parse_rss(xml, "Yahoo Finance", False)
        self.assertEqual(items[0].title, "Strategy Inc buys bitcoin")
        self.assertTrue(items[0].published)


class ChainTests(unittest.TestCase):
    def test_large_outgoing_once(self) -> None:
        self.assertTrue(valid_address(ADDR))
        self.assertEqual(normalize_addresses([]), [])
        watched = WatchedAddress(ADDR, "自核地址", "自己的笔记")
        tx = {
            "txid": "aa" * 32,
            "vin": [{"prevout": {"scriptpubkey_address": ADDR, "value": 150 * SATS}}],
            "vout": [{"scriptpubkey_address": "bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq", "value": 150 * SATS - 5000}],
        }
        dust = {
            "txid": "bb" * 32,
            "vin": [{"prevout": {"scriptpubkey_address": ADDR, "value": int(0.01 * SATS)}}],
            "vout": [{"scriptpubkey_address": "bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq", "value": int(0.009 * SATS)}],
        }
        moves = classify_transactions(watched, [tx, dust], seen_txids=set(), alert_btc=100, unusual_fraction=0.25, unusual_min_btc=10, balance_now=None)
        self.assertEqual([item.txid for item in moves], [tx["txid"]])
        self.assertEqual(moves[0].direction, "转出")
        again = classify_transactions(watched, [tx], seen_txids={tx["txid"]}, alert_btc=100, unusual_fraction=0.25, unusual_min_btc=10, balance_now=None)
        self.assertEqual(again, [])

    def test_unusual_fraction(self) -> None:
        watched = WatchedAddress(ADDR)
        tx = {
            "txid": "cc" * 32,
            "vin": [{"prevout": {"scriptpubkey_address": ADDR, "value": 20 * SATS}}],
            "vout": [{"scriptpubkey_address": "bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq", "value": 20 * SATS}],
        }
        moves = classify_transactions(
            watched,
            [tx],
            seen_txids=set(),
            alert_btc=100,
            unusual_fraction=0.25,
            unusual_min_btc=10,
            balance_now=60 * SATS,
        )
        self.assertEqual(moves[0].reason, "大比例转出")


class PressTests(unittest.TestCase):
    def test_links_and_block_page(self) -> None:
        html = '<a href="/press/strategy-acquires">Strategy Acquires 250 BTC and Repurchases STRC this week</a>'
        links = parse_press_links(html)
        self.assertEqual(links[0][1], "https://www.strategy.com/press/strategy-acquires")
        self.assertTrue(press_blocked(403, "<HTML><TITLE>Access Denied</TITLE>"))


class HttpTests(unittest.TestCase):
    def test_retries_then_returns(self) -> None:
        calls = {"n": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["n"] += 1
            if calls["n"] == 1:
                return httpx.Response(503, text="busy")
            return httpx.Response(200, text="ok")

        client = HttpClient(5, 2, "StrategyWatch test@example.com", "browser", client=httpx.Client(transport=httpx.MockTransport(handler)), sleeper=lambda _seconds: None)
        self.assertEqual(client.get_text("https://example.test/a"), "ok")
        self.assertEqual(calls["n"], 2)
        client.close()

    def test_forbidden_is_not_retried(self) -> None:
        calls = {"n": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["n"] += 1
            self.assertIn("example.com", request.headers["User-Agent"])
            return httpx.Response(403, text="no")

        client = HttpClient(5, 3, "StrategyWatch person@example.com", "browser", client=httpx.Client(transport=httpx.MockTransport(handler)), sleeper=lambda _seconds: None)
        with self.assertRaises(PermissionError):
            client.get_text("https://www.sec.gov/x", sec=True)
        self.assertEqual(calls["n"], 1)
        client.close()


class ConfigTests(unittest.TestCase):
    def test_example_has_no_secrets_and_no_addresses(self) -> None:
        cfg = load_config(ROOT / "config.example.yaml")
        self.assertIn("0001050446", cfg["sec"]["atom_8k_url"])
        self.assertIn("CIK0001050446", cfg["sec"]["submissions_url"])
        self.assertEqual(cfg["chain"]["addresses"], [])
        self.assertEqual(cfg["telegram"]["bot_token"], "")
        self.assertEqual(cfg["telegram"]["chat_id"], "")
        self.assertEqual(cfg["webhook"]["url"], "")
        self.assertEqual(cfg["email"]["smtp_password"], "")
        self.assertIn("8-K", cfg["sec"]["forms"])
        self.assertNotIn("DEFA14A", cfg["sec"]["forms"])
        enabled = [item["handle"] for item in cfg["x"]["accounts"] if item.get("enabled", True)]
        self.assertEqual(enabled, ["saylor", "Strategy"])
        self.assertTrue(cfg["x"]["enabled"])
        self.assertGreaterEqual(cfg["x"]["interval_seconds"], 45)
        self.assertLessEqual(cfg["x"]["interval_seconds"] + cfg["x"]["jitter_seconds"], 120)
        text = html_to_text("<table><tr><td>BTC</td><td>1</td></tr></table>")
        self.assertIn("BTC", text)
        self.assertIn("1", text)


class XTests(unittest.TestCase):
    def test_feed_keeps_only_that_account(self) -> None:
        xml = """<?xml version="1.0"?><rss version="2.0"><channel>
        <item><title>other person</title><link>https://x.com/ColeMacro/status/10</link></item>
        <item><title>Strategy bought bitcoin</title><link>https://x.com/saylor/status/20</link></item>
        </channel></rss>"""
        posts, ok = parse_feed(xml, "saylor")
        self.assertTrue(ok)
        self.assertEqual([post.post_id for post in posts], ["20"])
        self.assertEqual(posts[0].url, "https://x.com/saylor/status/20")

    def test_syndication_skips_plain_retweets(self) -> None:
        html = """<html><script id="__NEXT_DATA__" type="application/json">
        {"props":{"pageProps":{"timeline":{"entries":[
          {"tweet":{"id_str":"31","full_text":"own post","user":{"screen_name":"saylor"}}},
          {"tweet":{"id_str":"32","full_text":"RT someone","user":{"screen_name":"saylor"},
                    "retweeted_status":{"id_str":"99","full_text":"original","user":{"screen_name":"other"}}}}
        ]}}}}
        </script></html>"""
        posts, ok = parse_syndication(html, "saylor")
        self.assertTrue(ok)
        self.assertEqual([post.post_id for post in posts], ["31"])

    def test_rate_limit_page_is_not_a_timeline(self) -> None:
        posts, ok = parse_syndication("Rate limit exceeded", "saylor")
        self.assertFalse(ok)
        self.assertEqual(posts, [])

    def test_seed_then_one_new_post(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = State(root / "state.json")
            notifier = Recording()
            app = service(root, state, notifier)
            seen = {
                "saylor": [XPost("100", "saylor", "bitcoin forever", "https://x.com/saylor/status/100")],
                "Strategy": [],
            }

            def fetch(handle: str):
                return list(seen[handle])

            app._fetch_x_posts = fetch
            self.assertEqual(app.poll_x(), 0)
            self.assertEqual(notifier.alerts, [])
            seen["saylor"].append(XPost("200", "saylor", "we sold bitcoin", "https://x.com/saylor/status/200"))
            self.assertEqual(app.poll_x(), 1)
            self.assertEqual(app.poll_x(), 0)
            alert = notifier.alerts[0]
            self.assertTrue(alert.title.startswith("【重要】"))
            self.assertIn("@saylor", alert.body)
            self.assertIn("sold bitcoin", alert.body)
            self.assertEqual(alert.url, "https://x.com/saylor/status/200")
            self.assertEqual(alert.source, "X")
            app.client.close()


if __name__ == "__main__":
    unittest.main()
