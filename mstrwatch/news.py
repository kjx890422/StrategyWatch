"""Public RSS and Chinese flash endpoints, filtered and de-duplicated."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qs, parse_qsl, urlencode, urlparse, urlunparse

from mstrwatch.state import State
from mstrwatch.textutil import local_name, parse_xml, strip_tags

_CHINA = timezone(timedelta(hours=8))


@dataclass
class NewsItem:
    source: str
    title: str
    url: str
    published: float | None
    text: str
    require_company: bool

    @property
    def url_key(self) -> str:
        return canonical_url(self.url)

    @property
    def title_key(self) -> str:
        return title_key(self.title)


def canonical_url(url: str) -> str:
    if not url:
        return ""
    parsed = urlparse(url.strip())
    if "bing.com" in parsed.netloc and "url" in parse_qs(parsed.query):
        inner = parse_qs(parsed.query).get("url", [""])[0]
        if inner.startswith("http"):
            parsed = urlparse(inner)
    query = [(key, value) for key, value in parse_qsl(parsed.query, keep_blank_values=False) if not key.lower().startswith("utm_")]
    return urlunparse(parsed._replace(query=urlencode(query), fragment=""))


def title_key(title: str) -> str:
    text = (title or "").casefold()
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"[^\w\u4e00-\u9fff]+", "", text, flags=re.UNICODE)
    return text[:80]


def mentions(text: str, terms: list[str]) -> bool:
    hay = (text or "").casefold()
    for term in terms:
        needle = term.casefold().strip()
        if not needle:
            continue
        if re.search(r"[a-z0-9]", needle):
            if re.search(rf"(?<![a-z0-9]){re.escape(needle)}(?![a-z0-9])", hay):
                return True
        elif needle in hay:
            return True
    return False


def too_old(published: float | None, max_age_hours: float, now: float) -> bool:
    if published is None:
        return False
    return (now - published) > max_age_hours * 3600


def parse_rss(xml_text: str, source: str, require_company: bool) -> list[NewsItem]:
    root = parse_xml(xml_text)
    items: list[NewsItem] = []
    for node in root.iter():
        if local_name(node.tag) != "item":
            continue
        title = ""
        link = ""
        description = ""
        pubdate = ""
        for child in list(node):
            name = local_name(child.tag)
            value = "".join(child.itertext()).strip()
            if name == "title":
                title = strip_tags(value)
            elif name == "link":
                link = value
            elif name == "description":
                description = strip_tags(value)
            elif name == "pubDate":
                pubdate = value
        if not title:
            continue
        items.append(
            NewsItem(
                source=source,
                title=title,
                url=link,
                published=_rss_time(pubdate),
                text=f"{title}\n{description}",
                require_company=require_company,
            )
        )
    return items


def _rss_time(value: str) -> float | None:
    if not value:
        return None
    try:
        return parsedate_to_datetime(value).timestamp()
    except (TypeError, ValueError, IndexError):
        return None


def parse_cls(payload: dict, source: str, require_company: bool) -> list[NewsItem]:
    rows = ((payload or {}).get("data") or {}).get("roll_data") or []
    items: list[NewsItem] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        text = (row.get("content") or row.get("brief") or row.get("title") or "").strip()
        if not text:
            continue
        item_id = row.get("id")
        url = f"https://www.cls.cn/detail/{item_id}" if item_id else ""
        published = None
        if row.get("ctime"):
            try:
                published = float(row["ctime"])
            except (TypeError, ValueError):
                published = None
        items.append(
            NewsItem(
                source=source,
                title=text[:180],
                url=url or text[:80],
                published=published,
                text=text,
                require_company=require_company,
            )
        )
    return items


def parse_wallstcn(payload: dict, source: str, require_company: bool) -> list[NewsItem]:
    rows = ((payload or {}).get("data") or {}).get("items") or []
    items: list[NewsItem] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        text = (row.get("content_text") or row.get("title") or "").strip()
        if not text:
            continue
        item_id = row.get("id")
        url = row.get("uri") or (f"https://wallstreetcn.com/livenews/{item_id}" if item_id else text[:80])
        published = None
        if row.get("display_time"):
            try:
                published = float(row["display_time"])
            except (TypeError, ValueError):
                published = None
        items.append(
            NewsItem(
                source=source,
                title=text[:180],
                url=str(url),
                published=published,
                text=text,
                require_company=require_company,
            )
        )
    return items


def parse_eastmoney(payload: dict, source: str, require_company: bool) -> list[NewsItem]:
    rows = ((payload or {}).get("data") or {}).get("list") or []
    items: list[NewsItem] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        title = (row.get("title") or "").strip()
        summary = (row.get("summary") or "").strip()
        if not title and not summary:
            continue
        url = (row.get("uniqueUrl") or row.get("url") or "").strip()
        published = _china_stamp(str(row.get("showTime") or ""))
        items.append(
            NewsItem(
                source=source,
                title=(title or summary)[:180],
                url=url or title[:80],
                published=published,
                text=f"{title}\n{summary}",
                require_company=require_company,
            )
        )
    return items


def _china_stamp(value: str) -> float | None:
    if not value:
        return None
    try:
        parsed = datetime.strptime(value.strip(), "%Y-%m-%d %H:%M:%S").replace(tzinfo=_CHINA)
    except ValueError:
        return None
    return parsed.timestamp()


def parse_source(kind: str, payload, source: str, require_company: bool) -> list[NewsItem]:
    if kind == "rss":
        return parse_rss(payload, source, require_company)
    if kind == "cls":
        return parse_cls(payload, source, require_company)
    if kind == "wallstcn":
        return parse_wallstcn(payload, source, require_company)
    if kind == "eastmoney":
        return parse_eastmoney(payload, source, require_company)
    return []


def select_alerts(
    items: list[NewsItem],
    state: State,
    *,
    source_key: str,
    company_terms: list[str],
    alert_terms: list[str],
    max_age_hours: float,
    max_alerts: int,
    now: float,
) -> list[tuple[NewsItem, bool]]:
    if not state.bootstrapped(source_key):
        state.add_many("news_urls", [item.url_key for item in items if item.url_key])
        state.add_many("news_titles", [item.title_key for item in items if item.title_key])
        state.mark_bootstrapped(source_key)
        return []
    chosen: list[tuple[NewsItem, bool]] = []
    for item in items:
        if item.url_key and state.has("news_urls", item.url_key):
            continue
        if state.titles_conflict(item.title_key):
            _remember(state, item)
            continue
        if too_old(item.published, max_age_hours, now):
            _remember(state, item)
            continue
        if item.require_company and not mentions(item.text, company_terms):
            continue
        important = mentions(item.text, alert_terms)
        chosen.append((item, important))
    # Leave the overflow unseen so the next poll sends the next batch instead of dropping it.
    return chosen[:max_alerts]


def remember_item(state: State, item: NewsItem) -> None:
    _remember(state, item)


def _remember(state: State, item: NewsItem) -> None:
    if item.url_key:
        state.add("news_urls", item.url_key)
    if item.title_key:
        state.add("news_titles", item.title_key)
