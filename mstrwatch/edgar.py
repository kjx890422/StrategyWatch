"""SEC EDGAR: company 8-K Atom feed, with the official submissions JSON as fallback."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from mstrwatch.state import State
from mstrwatch.summarize import attention_reasons, extract_facts, render_facts
from mstrwatch.textutil import html_to_text, local_name, parse_xml, strip_tags

log = logging.getLogger("mstrwatch")

FORM_HINTS = {
    "8-K": "临时报告",
    "8-K/A": "临时报告修订",
    "10-Q": "季报",
    "10-Q/A": "季报修订",
    "10-K": "年报",
    "10-K/A": "年报修订",
    "424B5": "招股补充，常见于 ATM 增发",
    "424B3": "招股补充",
    "S-3": "货架注册",
    "S-3/A": "货架注册修订",
    "FWP": "自由书写招股材料",
}


@dataclass
class Filing:
    accession: str
    form: str
    filed: str = ""
    updated: str = ""
    url: str = ""
    items: str = ""
    primary_document: str = ""
    title: str = ""

    def merge(self, other: "Filing") -> "Filing":
        return Filing(
            accession=self.accession,
            form=self.form or other.form,
            filed=self.filed or other.filed,
            updated=self.updated or other.updated,
            url=self.url or other.url,
            items=self.items or other.items,
            primary_document=self.primary_document or other.primary_document,
            title=self.title or other.title,
        )


def _child_text(parent, name: str) -> str:
    for child in parent:
        if local_name(child.tag) == name:
            return (child.text or "").strip()
    return ""


def _link_href(entry) -> str:
    for child in entry:
        if local_name(child.tag) == "link":
            href = child.attrib.get("href") or ""
            if href:
                return href
    return ""


def parse_atom(xml_text: str) -> list[Filing]:
    root = parse_xml(xml_text)
    filings: list[Filing] = []
    for entry in root:
        if local_name(entry.tag) != "entry":
            continue
        content = None
        for child in entry:
            if local_name(child.tag) == "content":
                content = child
                break
        accession = ""
        form = ""
        filed = ""
        items = ""
        url = _link_href(entry)
        if content is not None:
            accession = _child_text(content, "accession-number")
            form = _child_text(content, "filing-type")
            filed = _child_text(content, "filing-date")
            items = _child_text(content, "items-desc")
            url = _child_text(content, "filing-href") or url
        if not accession:
            entry_id = _child_text(entry, "id")
            match = re.search(r"accession-number=([0-9]{10}-[0-9]{2}-[0-9]{6})", entry_id)
            accession = match.group(1) if match else ""
        if not form:
            for child in entry:
                if local_name(child.tag) == "category" and child.attrib.get("term"):
                    form = child.attrib["term"]
                    break
        title = _child_text(entry, "title")
        updated = _child_text(entry, "updated")
        summary = strip_tags(_child_text(entry, "summary"))
        if not items and "Item" in summary:
            items = summary
        if accession and form:
            filings.append(
                Filing(
                    accession=accession,
                    form=form.strip(),
                    filed=filed,
                    updated=updated,
                    url=url,
                    items=items,
                    title=title,
                )
            )
    return filings


def parse_submissions(payload: dict, forms: set[str]) -> list[Filing]:
    recent = ((payload or {}).get("filings") or {}).get("recent") or {}
    accessions = recent.get("accessionNumber") or []
    found: list[Filing] = []
    wanted = {item.upper() for item in forms}
    cik = str((payload or {}).get("cik") or "0001050446")
    for index, accession in enumerate(accessions):
        form = str(_at(recent, "form", index)).strip()
        if form.upper() not in wanted:
            continue
        filed = str(_at(recent, "filingDate", index))
        primary = str(_at(recent, "primaryDocument", index))
        items = str(_at(recent, "items", index) or "")
        updated = str(_at(recent, "acceptanceDateTime", index) or "")
        url = archive_url(cik, accession, f"{accession}-index.html")
        found.append(
            Filing(
                accession=accession,
                form=form,
                filed=filed,
                updated=updated,
                url=url,
                items=items.replace(",", ", "),
                primary_document=primary,
            )
        )
    return found


def _at(columns: dict, name: str, index: int) -> str:
    values = columns.get(name) or []
    if index >= len(values):
        return ""
    value = values[index]
    return "" if value is None else str(value)


def archive_url(cik: str, accession: str, filename: str) -> str:
    cik_path = str(int(str(cik).lstrip("0") or "0"))
    folder = accession.replace("-", "")
    name = filename.lstrip("/")
    return f"https://www.sec.gov/Archives/edgar/data/{cik_path}/{folder}/{name}"


def filter_forms(filings: list[Filing], forms: set[str]) -> list[Filing]:
    wanted = {item.upper() for item in forms}
    return [item for item in filings if item.form.upper() in wanted]


def merge_filings(filings: list[Filing]) -> list[Filing]:
    ordered: dict[str, Filing] = {}
    for item in filings:
        current = ordered.get(item.accession)
        ordered[item.accession] = item if current is None else current.merge(item)
    return list(ordered.values())


def plan_new_filings(
    state: State,
    *,
    atom: list[Filing],
    submissions: list[Filing],
    atom_ok: bool,
    submissions_ok: bool,
) -> list[Filing]:
    """Seed each source on its first good response. Later polls return only new accessions."""
    fresh: list[Filing] = []
    if atom_ok and atom:
        fresh.extend(_take_new(state, "edgar-atom", atom))
    if submissions_ok and submissions:
        fresh.extend(_take_new(state, "edgar-json", submissions))
    unique: dict[str, Filing] = {}
    for item in fresh:
        current = unique.get(item.accession)
        unique[item.accession] = item if current is None else current.merge(item)
    return sorted(unique.values(), key=lambda item: (item.filed, item.accession))


def _take_new(state: State, seed_key: str, filings: list[Filing]) -> list[Filing]:
    if not state.bootstrapped(seed_key):
        state.add_many("filings", [item.accession for item in filings])
        state.mark_bootstrapped(seed_key)
        log.info("已记下现有 %s 备案 %s 条，之后只提醒新出现的。", seed_key, len(filings))
        return []
    return [item for item in filings if not state.has("filings", item.accession)]


def friendly_items(items: str) -> str:
    text = items.strip()
    text = re.sub(r"(?i)\bitems?\b", "", text)
    text = text.replace(" and ", "、").replace(",", "、")
    text = re.sub(r"\s*、\s*", "、", text)
    text = re.sub(r"\s+", " ", text).strip(" 、")
    return text or items.strip()


def primary_name_from_index(html: str) -> str:
    for href in re.findall(r'href="([^"]+\.htm)"', html or "", flags=re.I):
        name = href.split("/")[-1]
        if "index" in name.lower():
            continue
        return name
    return ""


def describe_filing(filing: Filing, text: str, *, reserve_warn_million: float, drill: bool) -> tuple[str, str, str, bool]:
    facts = extract_facts(text) if text else None
    hint = FORM_HINTS.get(filing.form.upper(), filing.form)
    lines: list[str] = []
    if drill:
        lines.append("这是本地演练，用来确认提醒能弹出。下面沿用一份已经公开的 8-K 正文。")
    lines.append(f"{filing.filed or '日期未知'} 提交 {filing.form}（{hint}）。")
    if filing.items:
        lines.append(f"事项：{friendly_items(filing.items)}。")
    important = False
    if facts is not None and facts.any_figures:
        lines.extend(render_facts(facts))
        reasons = attention_reasons(facts, reserve_warn_million)
        if reasons:
            important = True
            lines.insert(1 if drill else 0, "留意：" + "；".join(reasons) + "。")
    elif filing.form.upper() in {"8-K", "8-K/A"}:
        lines.append("正文里没有抽出比特币或 STRC 数字，请打开 SEC 原文。")
    else:
        lines.append("这一类文件通常较长，程序只提醒你去看原文，不整本下载。")
    lines.append("来源：SEC EDGAR。")
    extra: list[str] = []
    if facts is not None and facts.btc_bought:
        extra.append(f"买入 {facts.btc_bought} 枚")
    if facts is not None and facts.strc_known and facts.strc_million not in {"", "-", "0"}:
        extra.append("回购 STRC")
    elif facts is not None and facts.strc_known:
        extra.append("本周未回购 STRC")
    title = f"SEC 新 {filing.form}" + (("：" + "，".join(extra)) if extra else f"：{hint}")
    if important:
        title = "【留意】" + title
    if drill:
        title = "【演练】" + title
    body = "\n".join(lines)
    return title, body, toast_text(lines, drill), important


def toast_text(lines: list[str], drill: bool) -> str:
    prefixes = ("买入", "回购", "本周", "累计", "美元", "动用", "申报", "留意", "区间", "其中")
    picked = [line for line in lines if line.startswith(prefixes)]
    if not picked:
        picked = [line for line in lines if not line.startswith("来源")]
    text = "".join(picked)
    if drill:
        text = "本地演练。" + text
    return text
