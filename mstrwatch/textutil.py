"""Small text helpers shared by the filing and news parsers."""

from __future__ import annotations

import html
import re
from html.parser import HTMLParser
from xml.etree import ElementTree as ET


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in ("script", "style"):
            self.skip += 1
        if tag in ("p", "div", "tr", "br", "li", "h1", "h2", "h3"):
            self.parts.append("\n")
        if tag in ("td", "th"):
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style") and self.skip:
            self.skip -= 1

    def handle_data(self, data: str) -> None:
        if not self.skip:
            self.parts.append(data)


def html_to_text(raw: str) -> str:
    parser = _TextExtractor()
    parser.feed(raw or "")
    parser.close()
    text = "".join(parser.parts)
    text = text.replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*", "\n", text)
    return text


def flatten(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def strip_tags(value: str) -> str:
    text = html.unescape(value or "")
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def parse_xml(text: str) -> ET.Element:
    cleaned = (text or "").lstrip("\ufeff")
    if cleaned.startswith("<?xml"):
        cleaned = cleaned.split("?>", 1)[1]
    return ET.fromstring(cleaned)


def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]
