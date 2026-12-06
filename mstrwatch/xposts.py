"""Public X posts for verified accounts. No login, cookie, or developer key."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from mstrwatch.news import mentions
from mstrwatch.state import State
from mstrwatch.textutil import local_name, parse_xml, strip_tags

_HANDLE = re.compile(r"^[A-Za-z0-9_]{1,15}$")
_STATUS = re.compile(r"(?:https?://)?(?:www\.)?(?:x|twitter)\.com/([^/?#]+)/status/(\d+)", re.I)
_SKIP_KEYS = {"retweeted_status", "retweeted_status_result", "quoted_status", "quoted_status_result"}


@dataclass
class XPost:
    post_id: str
    handle: str
    text: str
    url: str


def normalize_handle(value: str) -> str:
    handle = (value or "").strip().lstrip("@")
    if not _HANDLE.match(handle):
        return ""
    return handle


def post_url(handle: str, post_id: str) -> str:
    return f"https://x.com/{handle}/status/{post_id}"


def parse_feed(xml_text: str, handle: str) -> tuple[list[XPost], bool]:
    """RSS/Atom from a public mirror. Returns posts by this handle, and whether the document was a feed."""
    wanted = handle.lower()
    try:
        root = parse_xml(xml_text)
    except Exception:
        return [], False
    if local_name(root.tag) not in {"rss", "feed", "RDF"}:
        return [], False
    found: list[XPost] = []
    seen: set[str] = set()
    for node in root.iter():
        if local_name(node.tag) not in {"item", "entry"}:
            continue
        link = ""
        title = ""
        for child in list(node):
            name = local_name(child.tag)
            if name == "link":
                link = (child.attrib.get("href") or child.text or link).strip()
            elif name in {"title", "description", "content", "summary"} and not title:
                title = strip_tags("".join(child.itertext()))
            elif name == "guid" and not link:
                link = (child.text or "").strip()
        match = _STATUS.search(link)
        if not match:
            continue
        author, post_id = match.group(1), match.group(2)
        if author.lower() != wanted or post_id in seen:
            continue
        seen.add(post_id)
        text = re.sub(r"\s+", " ", title).strip()
        found.append(XPost(post_id=post_id, handle=handle, text=text, url=post_url(handle, post_id)))
    return found, True


def parse_syndication(body: str, handle: str) -> tuple[list[XPost], bool]:
    """Twitter's public embed timeline. The page embeds tweet JSON and needs no API key."""
    raw = body or ""
    if "Rate limit exceeded" in raw[:200] or raw.strip() in {"", "Rate limit exceeded"}:
        return [], False
    payload = _next_data(raw)
    if payload is None:
        if "<html" in raw[:500].lower() or raw.lstrip().startswith("{"):
            payload = _loose_json(raw)
        else:
            return [], False
    if payload is None:
        return [], False
    wanted = handle.lower()
    found: list[XPost] = []
    seen: set[str] = set()
    for tweet in _tweets(payload):
        screen = tweet.get("screen_name") or ""
        post_id = str(tweet.get("id_str") or "")
        text = re.sub(r"\s+", " ", tweet.get("text") or "").strip()
        if screen.lower() != wanted or not post_id or post_id in seen:
            continue
        seen.add(post_id)
        found.append(XPost(post_id=post_id, handle=handle, text=text, url=post_url(handle, post_id)))
    return found, True


def _next_data(raw: str):
    match = re.search(
        r'<script[^>]+id="__NEXT_DATA__"[^>]*>(.*?)</script>',
        raw,
        flags=re.I | re.S,
    )
    if not match:
        return None
    try:
        return json.loads(match.group(1))
    except json.JSONDecodeError:
        return None


def _loose_json(raw: str):
    start = raw.find("{")
    end = raw.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        return json.loads(raw[start : end + 1])
    except json.JSONDecodeError:
        return None


def _tweets(node, inherited: str = ""):
    if isinstance(node, dict):
        screen = inherited
        user = node.get("user")
        if isinstance(user, dict):
            screen = user.get("screen_name") or (user.get("legacy") or {}).get("screen_name") or screen
        legacy = node.get("legacy") if isinstance(node.get("legacy"), dict) else None
        text = node.get("full_text") or node.get("text") or ""
        post_id = node.get("id_str") or ""
        if legacy:
            text = text or legacy.get("full_text") or legacy.get("text") or ""
            post_id = post_id or legacy.get("id_str") or ""
        is_retweet = any(key in node for key in ("retweeted_status", "retweeted_status_result"))
        if not is_retweet and legacy and any(key in legacy for key in ("retweeted_status", "retweeted_status_result")):
            is_retweet = True
        if post_id and text and screen and not is_retweet:
            yield {"id_str": str(post_id), "text": str(text), "screen_name": str(screen)}
        for key, value in node.items():
            if key in _SKIP_KEYS:
                continue
            yield from _tweets(value, screen if key != "user" else inherited)
    elif isinstance(node, list):
        for value in node:
            yield from _tweets(value, inherited)


def plan_posts(
    state: State,
    handle: str,
    posts: list[XPost],
    alert_terms: list[str],
    *,
    max_alerts: int = 5,
) -> list[tuple[XPost, bool]]:
    """First good poll records current ids. Later polls return only new ids, oldest first."""
    key = f"x:{handle.lower()}"
    if not state.bootstrapped(key):
        state.add_many("x_posts", [post.post_id for post in posts if post.post_id])
        state.mark_bootstrapped(key)
        return []
    fresh: list[tuple[XPost, bool]] = []
    seen: set[str] = set()
    ordered = sorted(posts, key=lambda post: int(post.post_id) if post.post_id.isdigit() else 0)
    for post in ordered:
        if not post.post_id or post.post_id in seen or state.has("x_posts", post.post_id):
            continue
        seen.add(post.post_id)
        fresh.append((post, mentions(post.text, alert_terms)))
    return fresh[:max_alerts]


def alert_copy(post: XPost, display_name: str, important: bool) -> tuple[str, str, str]:
    excerpt = post.text.strip() or "（这条帖没有文字）"
    short = excerpt if len(excerpt) <= 36 else excerpt[:36].rstrip() + "…"
    title = f"X @{post.handle}：{short}"
    if important:
        title = "【重要】" + title
    body = f"@{post.handle}（{display_name}）\n{excerpt[:500]}\n来源：X。"
    toast = body if len(body) < 420 else f"@{post.handle}（{display_name}）\n{excerpt[:280]}\n来源：X。"
    return title, body, toast
