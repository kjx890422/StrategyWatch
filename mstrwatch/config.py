"""Load config.yaml over built-in defaults. Secrets stay blank unless the user fills them in."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import yaml

DEFAULTS: dict[str, Any] = {
    "notify_on_start": True,
    "http": {
        "sec_user_agent": "StrategyWatch/1.0 (personal research; please-set-your-email@example.com)",
        "browser_user_agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        "timeout_seconds": 25,
        "retries": 3,
    },
    "sec": {
        "cik": "0001050446",
        "atom_8k_url": (
            "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=0001050446"
            "&type=8-K&dateb=&owner=exclude&count=10&output=atom"
        ),
        "submissions_url": "https://data.sec.gov/submissions/CIK0001050446.json",
        "forms": ["8-K", "8-K/A", "10-Q", "10-Q/A", "10-K", "10-K/A", "424B5", "424B3", "S-3", "S-3/A", "FWP"],
        "fetch_text_forms": ["8-K", "8-K/A"],
        "interval_seconds": 45,
        "jitter_seconds": 20,
        "max_document_bytes": 1200000,
        "reserve_warn_million": 100,
    },
    "x": {
        "enabled": True,
        "interval_seconds": 60,
        "jitter_seconds": 30,
        "max_alerts_per_poll": 5,
        "accounts": [
            {"handle": "saylor", "name": "Michael Saylor", "enabled": True},
            {"handle": "Strategy", "name": "Strategy", "enabled": True},
        ],
        "endpoints": [
            {
                "kind": "syndication",
                "url": "https://syndication.twitter.com/srv/timeline-profile/screen-name/{handle}",
            },
            {"kind": "rss", "url": "https://fxtwitter.com/{handle}/feed.xml?count=15"},
            {"kind": "rss", "url": "https://fixupx.com/{handle}/feed.xml?count=15"},
            {"kind": "rss", "url": "https://xfixup.com/{handle}/feed.xml?count=15"},
        ],
    },
    "press": {
        "enabled": True,
        "urls": ["https://www.strategy.com/press"],
        "interval_seconds": 900,
        "jitter_seconds": 120,
    },
    "chain": {
        "addresses": [],
        "alert_btc": 100,
        "unusual_fraction": 0.25,
        "unusual_min_btc": 10,
        "interval_seconds": 180,
        "jitter_seconds": 40,
        "endpoints": [
            "https://mempool.space/api",
            "https://blockstream.info/api",
        ],
        "explorer_tx": "https://mempool.space/tx/{txid}",
    },
    "news": {
        "interval_seconds": 420,
        "jitter_seconds": 90,
        "max_age_hours": 36,
        "max_alerts_per_poll": 5,
        "company_terms": [
            "MSTR",
            "STRC",
            "STRK",
            "STRF",
            "STRD",
            "MicroStrategy",
            "Strategy Inc",
            "微策略",
            "Michael Saylor",
            "Saylor",
            "塞勒",
        ],
        "alert_terms": [
            "death spiral",
            "死亡螺旋",
            "做空",
            "short seller",
            "short report",
            "卖出比特币",
            "出售比特币",
            "sold bitcoin",
            "sells bitcoin",
            "bitcoin sale",
            "减持比特币",
            "现金耗尽",
            "资金链",
            "脱锚",
            "跌破",
            "停止回购",
            "暂停回购",
            "回售",
            "convertible put",
            "可转债",
            "增发",
            "美元储备",
        ],
        "sources": [
            {
                "name": "必应新闻",
                "kind": "rss",
                "enabled": True,
                "require_company": True,
                "url": (
                    "https://www.bing.com/news/search?q=%28MSTR+OR+STRC+OR+MicroStrategy"
                    "+OR+%E5%BE%AE%E7%AD%96%E7%95%A5%29&format=rss&setlang=zh-CN"
                ),
            },
            {
                "name": "谷歌新闻",
                "kind": "rss",
                "enabled": True,
                "require_company": True,
                "url": (
                    "https://news.google.com/rss/search?q=MSTR+OR+STRC+OR+MicroStrategy"
                    "+OR+%E5%BE%AE%E7%AD%96%E7%95%A5&hl=zh-CN&gl=CN&ceid=CN:zh-Hans"
                ),
            },
            {
                "name": "Seeking Alpha",
                "kind": "rss",
                "enabled": True,
                "require_company": False,
                "url": "https://seekingalpha.com/api/sa/combined/MSTR.xml",
            },
            {
                "name": "Yahoo Finance",
                "kind": "rss",
                "enabled": True,
                "require_company": False,
                "url": "https://feeds.finance.yahoo.com/rss/2.0/headline?s=MSTR&region=US&lang=en-US",
            },
            {
                "name": "财联社电报",
                "kind": "cls",
                "enabled": True,
                "require_company": True,
                "url": "https://www.cls.cn/api/cache?app=CailianpressWeb&name=telegraph&os=web&sv=8.7.9",
            },
            {
                "name": "华尔街见闻快讯",
                "kind": "wallstcn",
                "enabled": True,
                "require_company": True,
                "url": "https://api-one.wallstcn.com/apiv1/content/lives?channel=global-channel&limit=30",
            },
            {
                "name": "东方财富",
                "kind": "eastmoney",
                "enabled": True,
                "require_company": True,
                "url": (
                    "https://np-listapi.eastmoney.com/comm/web/getNewsByColumns"
                    "?client=web&biz=web_news_col&column=350&order=1&needInteractData=0"
                    "&page_index=1&page_size=30&req_trace=mstrwatch"
                ),
            },
        ],
    },
    "telegram": {"bot_token": "", "chat_id": ""},
    "webhook": {"url": ""},
    "email": {
        "smtp_host": "",
        "smtp_port": 587,
        "smtp_user": "",
        "smtp_password": "",
        "mail_from": "",
        "mail_to": "",
        "use_tls": True,
    },
}


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def load_config(path: Path) -> dict[str, Any]:
    raw: dict[str, Any] = {}
    if path.exists():
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
        if loaded is None:
            loaded = {}
        if not isinstance(loaded, dict):
            raise SystemExit(f"配置文件必须是映射：{path}")
        raw = loaded
    return deep_merge(DEFAULTS, raw)


def ensure_config(root: Path) -> Path:
    path = root / "config.yaml"
    example = root / "config.example.yaml"
    if not path.exists() and example.exists():
        path.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")
    return path
