"""Best-effort read of strategy.com/press. Many networks receive HTTP 403."""

from __future__ import annotations

import re


def parse_press_links(html: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    seen: set[str] = set()
    for href, inner in re.findall(r'<a\b[^>]*href="([^"]+)"[^>]*>(.*?)</a>', html or "", flags=re.I | re.S):
        title = re.sub(r"<[^>]+>", " ", inner)
        title = re.sub(r"\s+", " ", title).strip()
        if len(title) < 24:
            continue
        if href.startswith("/"):
            href = "https://www.strategy.com" + href
        if not href.startswith("http"):
            continue
        key = href.split("#", 1)[0]
        if key in seen:
            continue
        seen.add(key)
        found.append((title, key))
    return found


def press_blocked(status: int, body: str) -> bool:
    if status in (401, 403):
        return True
    sample = (body or "")[:500].lower()
    return "access denied" in sample or "errors.edgesuite.net" in sample


def note_blocked(status: int) -> str:
    return f"官网新闻页返回 {status}，已跳过。SEC 备案仍会继续检查。"
