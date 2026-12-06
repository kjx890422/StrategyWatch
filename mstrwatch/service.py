"""One polling cycle, the background loop, and the offline 8-K drill."""

from __future__ import annotations

import logging
import random
import threading
import time
from datetime import datetime
from pathlib import Path

from mstrwatch.chain import (
    ChainMove,
    balance_sats,
    classify_transactions,
    normalize_addresses,
    short_address,
    valid_address,
)
from mstrwatch.edgar import (
    archive_url,
    describe_filing,
    filter_forms,
    merge_filings,
    parse_atom,
    parse_submissions,
    plan_new_filings,
    primary_name_from_index,
)
from mstrwatch.http_client import HttpClient
from mstrwatch.news import parse_source, remember_item, select_alerts
from mstrwatch.notify import Alert, Notifier
from mstrwatch.press import note_blocked, parse_press_links, press_blocked
from mstrwatch.state import State
from mstrwatch.textutil import html_to_text
from mstrwatch.xposts import alert_copy, normalize_handle, parse_feed, parse_syndication, plan_posts

log = logging.getLogger("mstrwatch")

KIND_HEADERS = {
    "cls": {"Referer": "https://www.cls.cn/telegraph"},
    "wallstcn": {"Referer": "https://wallstreetcn.com/", "Origin": "https://wallstreetcn.com"},
    "eastmoney": {"Referer": "https://finance.eastmoney.com/"},
}


class Watcher:
    def __init__(self, name: str, interval: float, jitter: float):
        self.name = name
        self.interval = interval
        self.jitter = jitter
        self.failures = 0
        self.next_at = 0.0
        self.last_note = ""

    def schedule(self, now: float) -> None:
        self.next_at = now + delay_for(self.interval, self.jitter, self.failures)


def delay_for(interval: float, jitter: float, failures: int) -> float:
    spread = random.uniform(0, max(0.0, jitter))
    if failures <= 0:
        return max(5.0, interval) + spread
    return min(900.0, max(5.0, interval) * min(8, 2 ** (failures - 1))) + spread


class Service:
    def __init__(self, root: Path, cfg: dict, state: State, notifier: Notifier, client: HttpClient):
        self.root = root
        self.cfg = cfg
        self.state = state
        self.notifier = notifier
        self.client = client
        self.started = time.time()
        sec = cfg["sec"]
        xcfg = cfg.get("x") or {}
        press = cfg["press"]
        chain = cfg["chain"]
        news = cfg["news"]
        self.watchers = [
            Watcher("edgar", float(sec["interval_seconds"]), float(sec["jitter_seconds"])),
            Watcher("x", float(xcfg.get("interval_seconds") or 60), float(xcfg.get("jitter_seconds") or 30)),
            Watcher("press", float(press["interval_seconds"]), float(press["jitter_seconds"])),
            Watcher("chain", float(chain["interval_seconds"]), float(chain["jitter_seconds"])),
            Watcher("news", float(news["interval_seconds"]), float(news["jitter_seconds"])),
        ]
        self._lock = threading.Lock()
        self.status: dict = {}
        self._detail = ""
        self._warned_at: dict[str, float] = {}

    def run_forever(self, stop: threading.Event, wake: threading.Event) -> None:
        if self.cfg.get("notify_on_start", True):
            self.notifier.send(
                Alert(
                    source="程序",
                    title="Strategy 盯盘已在运行",
                    body=(
                        "现有备案、新闻和已公开的 X 帖会先记下来。之后出现新的 8-K、相关新闻、"
                        "新帖，或你填写的比特币地址有大额进出时再提醒。电脑睡眠后不会检查。"
                    ),
                    url="",
                )
            )
        while not stop.is_set():
            self.run_due()
            delay = self._seconds_until_next()
            wake.wait(timeout=delay)
            wake.clear()

    def run_due(self) -> None:
        now = time.time()
        for watcher in self.watchers:
            if watcher.next_at > now:
                continue
            self._run_one(watcher)
            watcher.schedule(time.time())
        self._write_status()

    def run_all_once(self) -> None:
        for watcher in self.watchers:
            self._run_one(watcher)
            watcher.schedule(time.time())
        self._write_status()

    def request_now(self) -> None:
        with self._lock:
            for watcher in self.watchers:
                watcher.next_at = 0.0

    def _seconds_until_next(self) -> float:
        now = time.time()
        upcoming = [max(0.1, watcher.next_at - now) for watcher in self.watchers]
        return max(0.2, min(upcoming) if upcoming else 5.0)

    def _run_one(self, watcher: Watcher) -> None:
        started = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        try:
            self._detail = ""
            count = {
                "edgar": self.poll_edgar,
                "x": self.poll_x,
                "press": self.poll_press,
                "chain": self.poll_chain,
                "news": self.poll_news,
            }[watcher.name]()
            watcher.failures = 0
            extra = f"。{self._detail}" if self._detail else ""
            watcher.last_note = f"{started} 完成，新提醒 {count} 条{extra}"
            log.info("%s %s", watcher.name, watcher.last_note)
        except Exception as exc:
            watcher.failures += 1
            watcher.last_note = f"{started} 失败：{exc}"
            log.warning("%s 检查失败（第 %s 次）：%s", watcher.name, watcher.failures, exc)

    def poll_edgar(self, *, drill_filings=None, drill_text: str | None = None, drill: bool = False) -> int:
        sec = self.cfg["sec"]
        forms = set(sec["forms"])
        atom_filings: list = []
        json_filings: list = []
        atom_ok = False
        json_ok = False
        errors: list[str] = []
        if drill_filings is not None:
            atom_filings = drill_filings
            atom_ok = True
        else:
            try:
                xml_text = self.client.get_text(sec["atom_8k_url"], sec=True)
                atom_filings = filter_forms(parse_atom(xml_text), forms)
                atom_ok = True
            except Exception as exc:
                errors.append(f"Atom：{exc}")
            try:
                payload = self.client.get_json(sec["submissions_url"], sec=True)
                json_filings = parse_submissions(payload, forms)
                json_ok = True
            except Exception as exc:
                errors.append(f"submissions：{exc}")
            if not atom_ok and not json_ok:
                raise RuntimeError("；".join(errors) or "SEC 没有返回备案")
            if errors:
                log.warning("SEC 有一个来源失败，另一个会继续用：%s", "；".join(errors))
        if drill:
            fresh = drill_filings or []
            fresh = [item for item in fresh if not self.state.has("filings", item.accession)]
        else:
            fresh = plan_new_filings(
                self.state,
                atom=atom_filings,
                submissions=json_filings,
                atom_ok=atom_ok,
                submissions_ok=json_ok,
            )
        fresh = merge_filings(fresh)
        fetch_forms = {item.upper() for item in sec.get("fetch_text_forms") or []}
        sent = 0
        for filing in fresh:
            text = drill_text or ""
            if drill_text is None and filing.form.upper() in fetch_forms:
                text = self._filing_text(filing)
            title, body, toast_body, important = describe_filing(
                filing,
                text,
                reserve_warn_million=float(sec.get("reserve_warn_million") or 100),
                drill=drill,
            )
            self.notifier.send(
                Alert(
                    source="SEC",
                    title=title,
                    body=body,
                    url=filing.url,
                    important=important,
                    toast_body=toast_body,
                )
            )
            self.state.add("filings", filing.accession)
            sent += 1
        return sent

    def _filing_text(self, filing) -> str:
        sec = self.cfg["sec"]
        name = filing.primary_document
        if not name:
            try:
                index_html = self.client.get_text(filing.url, sec=True)
                name = primary_name_from_index(index_html)
            except Exception as exc:
                log.warning("读取备案目录失败 %s：%s", filing.accession, exc)
                return ""
        if not name:
            return ""
        url = archive_url(sec["cik"], filing.accession, name)
        try:
            raw = self.client.get_capped(url, int(sec.get("max_document_bytes") or 1200000), sec=True)
        except Exception as exc:
            log.warning("读取 8-K 正文失败 %s：%s", filing.accession, exc)
            return ""
        return html_to_text(raw)

    def poll_x(self) -> int:
        xcfg = self.cfg.get("x") or {}
        if not xcfg.get("enabled", True):
            self._detail = "X 监控已在配置里关闭"
            return 0
        accounts = []
        for account in xcfg.get("accounts") or []:
            if not account.get("enabled", True):
                continue
            handle = normalize_handle(str(account.get("handle") or ""))
            if not handle:
                log.warning("跳过无法识别的 X 账号：%s", account.get("handle"))
                continue
            accounts.append((handle, str(account.get("name") or handle)))
        if not accounts:
            self._detail = "没有启用的 X 账号"
            return 0
        alert_terms = list((self.cfg.get("news") or {}).get("alert_terms") or [])
        max_alerts = int(xcfg.get("max_alerts_per_poll") or 5)
        sent = 0
        ok = 0
        errors: list[str] = []
        for handle, display_name in accounts:
            try:
                posts = self._fetch_x_posts(handle)
            except Exception as exc:
                errors.append(f"@{handle}：{exc}")
                self._warn_hourly(f"x:{handle}", f"X @{handle} 拉取失败：{exc}")
                continue
            ok += 1
            seed_key = f"x:{handle.lower()}"
            first_seen = not self.state.bootstrapped(seed_key)
            fresh = plan_posts(self.state, handle, posts, alert_terms, max_alerts=max_alerts)
            if first_seen:
                log.info("已记下 @%s 当前 %s 条帖子，之后只提醒新帖。", handle, len(posts))
            for post, important in fresh:
                title, body, toast_body = alert_copy(post, display_name, important)
                self.notifier.send(
                    Alert(
                        source="X",
                        title=title,
                        body=body,
                        url=post.url,
                        important=important,
                        toast_body=toast_body,
                    )
                )
                self.state.add("x_posts", post.post_id)
                sent += 1
        if ok == 0:
            raise RuntimeError("；".join(errors) or "X 没有连上")
        if errors:
            self._detail = "部分账号失败，其余账号继续。" + "；".join(errors)
        return sent

    def _fetch_x_posts(self, handle: str):
        xcfg = self.cfg.get("x") or {}
        errors: list[str] = []
        for endpoint in xcfg.get("endpoints") or []:
            kind = str(endpoint.get("kind") or "rss")
            template = str(endpoint.get("url") or "")
            if "{handle}" not in template:
                continue
            url = template.format(handle=handle)
            headers = {}
            if kind == "syndication":
                headers["Referer"] = "https://platform.twitter.com/"
            try:
                # Short timeout so a blocked X network does not hold up SEC.
                response = self.client.get(url, sec=False, headers=headers, timeout=8, retries=1)
            except Exception as exc:
                errors.append(f"{kind} {type(exc).__name__}")
                continue
            if response.status_code != 200:
                errors.append(f"{kind} HTTP {response.status_code}")
                continue
            if kind == "rss":
                posts, parsed = parse_feed(response.text, handle)
            else:
                posts, parsed = parse_syndication(response.text, handle)
            if parsed:
                return posts
            errors.append(f"{kind} 没有解析到时间线")
        raise RuntimeError("；".join(errors) or "公开接口都没有返回时间线")

    def poll_press(self) -> int:
        press = self.cfg["press"]
        if not press.get("enabled", True):
            self._detail = "官网新闻已在配置里关闭"
            return 0
        sent = 0
        blocked = False
        for url in press.get("urls") or []:
            response = self.client.get(url, sec=False)
            if press_blocked(response.status_code, response.text):
                blocked = True
                self._warn_hourly(f"press:{url}", note_blocked(response.status_code) or "官网被拒绝")
                continue
            if response.status_code != 200:
                raise RuntimeError(f"HTTP {response.status_code} {url}")
            links = parse_press_links(response.text)
            key = "press"
            if not self.state.bootstrapped(key):
                self.state.add_many("press", [link for _title, link in links])
                self.state.mark_bootstrapped(key)
                log.info("已记下现有官网新闻 %s 条。", len(links))
                continue
            for title, link in links:
                if self.state.has("press", link):
                    continue
                self.notifier.send(
                    Alert(
                        source="官网",
                        title=f"官网新闻：{title[:40]}",
                        body=f"{title}\n来源：strategy.com/press。",
                        url=link,
                    )
                )
                self.state.add("press", link)
                sent += 1
        if blocked and sent == 0:
            self._detail = "官网页面被拒绝，已跳过。SEC 备案仍会检查"
            return 0
        return sent

    def poll_chain(self) -> int:
        chain = self.cfg["chain"]
        watched = normalize_addresses(chain.get("addresses"))
        if not watched:
            self._detail = "未配置地址。公司披露没有公布托管地址，所以默认不监控链上"
            return 0
        sent = 0
        seen_this_round: set[str] = set()
        for item in watched:
            if not valid_address(item.address):
                log.warning("跳过无法识别的比特币地址：%s", item.address[:18])
                continue
            txs, info = self._address_activity(item.address)
            seed_key = f"chain:{item.address}"
            txids = [tx.get("txid") for tx in txs if tx.get("txid")]
            if not self.state.bootstrapped(seed_key):
                self.state.add_many("txids", [txid for txid in txids if isinstance(txid, str)])
                self.state.mark_bootstrapped(seed_key)
                log.info("已记下地址 %s 的现有交易 %s 笔，之后只提醒新的大额进出。", short_address(item.address), len(txids))
                continue
            moves = classify_transactions(
                item,
                txs,
                seen_txids=set(self.state.data.get("txids") or []) | seen_this_round,
                alert_btc=float(chain.get("alert_btc") or 100),
                unusual_fraction=float(chain.get("unusual_fraction") or 0.25),
                unusual_min_btc=float(chain.get("unusual_min_btc") or 10),
                balance_now=balance_sats(info),
            )
            for move in moves:
                if move.txid in seen_this_round:
                    continue
                self._alert_move(move)
                self.state.add("txids", move.txid)
                seen_this_round.add(move.txid)
                sent += 1
            quiet = [txid for txid in txids if isinstance(txid, str) and txid not in seen_this_round]
            self.state.add_many("txids", quiet)
        return sent

    def _address_activity(self, address: str) -> tuple[list, dict | None]:
        endpoints = self.cfg["chain"].get("endpoints") or []
        last: Exception | None = None
        for base in endpoints:
            root = str(base).rstrip("/")
            try:
                txs = self.client.get_json(f"{root}/address/{address}/txs", sec=False)
            except Exception as exc:
                last = exc
                continue
            if not isinstance(txs, list):
                last = RuntimeError(f"{root} 没有返回交易列表")
                continue
            info = None
            try:
                loaded = self.client.get_json(f"{root}/address/{address}", sec=False)
                info = loaded if isinstance(loaded, dict) else None
            except Exception:
                info = None
            return txs, info
        raise last or RuntimeError("公开区块链接口都没有连上")

    def _alert_move(self, move: ChainMove) -> None:
        chain = self.cfg["chain"]
        label = move.label or short_address(move.address)
        template = chain.get("explorer_tx") or "https://mempool.space/tx/{txid}"
        url = str(template).replace("{txid}", move.txid)
        note = f"你的备注：{move.source_note}。" if move.source_note else ""
        body = (
            f"{label} {move.reason} {move.btc_text}（净{move.direction}）。"
            f"{note}"
            "这是你在 config.yaml 里填写的地址。"
            f"交易 {move.txid}。"
            "来源：公开区块链浏览器。"
        )
        self.notifier.send(
            Alert(
                source="链上",
                title=f"链上{move.reason}：{move.btc_text}",
                body=body,
                url=url,
                important=True,
            )
        )

    def poll_news(self) -> int:
        news = self.cfg["news"]
        company_terms = list(news.get("company_terms") or [])
        alert_terms = list(news.get("alert_terms") or [])
        sent = 0
        any_ok = False
        errors: list[str] = []
        for source in news.get("sources") or []:
            if not source.get("enabled", True):
                continue
            name = str(source.get("name") or source.get("kind") or "新闻")
            try:
                count = self._poll_news_source(source, company_terms, alert_terms)
                sent += count
                any_ok = True
            except Exception as exc:
                errors.append(f"{name}：{exc}")
                self._warn_hourly(f"news:{name}", f"新闻源 {name} 失败：{exc}")
        if not any_ok and errors:
            raise RuntimeError("；".join(errors))
        return sent

    def _poll_news_source(self, source: dict, company_terms: list[str], alert_terms: list[str]) -> int:
        news = self.cfg["news"]
        kind = str(source.get("kind") or "rss")
        name = str(source.get("name") or kind)
        headers = KIND_HEADERS.get(kind)
        if kind == "rss":
            payload = self.client.get_text(source["url"], sec=False, headers=headers)
        else:
            payload = self.client.get_json(source["url"], sec=False, headers=headers)
        items = parse_source(kind, payload, name, bool(source.get("require_company", True)))
        chosen = select_alerts(
            items,
            self.state,
            source_key=f"news:{name}",
            company_terms=company_terms,
            alert_terms=alert_terms,
            max_age_hours=float(news.get("max_age_hours") or 36),
            max_alerts=int(news.get("max_alerts_per_poll") or 5),
            now=time.time(),
        )
        for item, important in chosen:
            prefix = "【重要】" if important else ""
            self.notifier.send(
                Alert(
                    source=name,
                    title=f"{prefix}{name}：{item.title[:36]}",
                    body=f"{item.title}\n来源：{name}。",
                    url=item.url if item.url.startswith("http") else "",
                    important=important,
                )
            )
            remember_item(self.state, item)
        return len(chosen)

    def _warn_hourly(self, key: str, message: str) -> None:
        now = time.time()
        if now - self._warned_at.get(key, 0) < 3600:
            log.info("%s", message)
            return
        self._warned_at[key] = now
        log.warning("%s", message)

    def _write_status(self) -> None:
        from mstrwatch.notify import write_status

        snapshot = {
            "updated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "watchers": {
                watcher.name: {
                    "next_in_seconds": max(0, int(watcher.next_at - time.time())),
                    "failures": watcher.failures,
                    "note": watcher.last_note,
                }
                for watcher in self.watchers
            },
        }
        self.status = snapshot
        write_status(self.root / "data" / "status.json", snapshot)


def run_simulation(root: Path, cfg: dict, state: State, notifier: Notifier) -> tuple[int, int]:
    """Replay one recorded 8-K twice. The second pass must stay quiet."""
    atom_path = root / "fixtures" / "recorded-8k-atom.xml"
    excerpt_path = root / "fixtures" / "recorded-8k-excerpt.txt"
    filings = parse_atom(atom_path.read_text(encoding="utf-8"))
    excerpt = excerpt_path.read_text(encoding="utf-8")
    client = HttpClient(5, 1, "test", "test")
    try:
        service = Service(root, cfg, state, notifier, client)
        first = service.poll_edgar(drill_filings=filings, drill_text=excerpt, drill=True)
        second = service.poll_edgar(drill_filings=filings, drill_text=excerpt, drill=True)
        return first, second
    finally:
        client.close()
