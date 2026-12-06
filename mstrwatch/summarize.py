"""Pull BTC / STRC / cash figures out of a Strategy 8-K and phrase them in Chinese."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from mstrwatch.textutil import flatten

_MONTHS = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
}


@dataclass
class FilingFacts:
    period_start: str = ""
    period_end: str = ""
    btc_bought: str = ""
    buy_million: str = ""
    week_avg_price: str = ""
    btc_held: str = ""
    avg_cost: str = ""
    strc_shares: str = ""
    strc_million: str = ""
    strc_known: bool = False
    reserve_used_million: str = ""
    usd_reserve: str = ""
    usd_reserve_unit: str = ""
    usd_cash: str = ""
    usd_cash_unit: str = ""
    mstr_proceeds_million: str = ""
    btc_sold: str = ""
    notes: list[str] = field(default_factory=list)

    @property
    def any_figures(self) -> bool:
        return bool(self.btc_bought or self.btc_held or self.strc_known or self.usd_reserve or self.btc_sold)


def _iso_date(text: str) -> str:
    match = re.match(r"([A-Za-z]+)\s+(\d{1,2}),\s*(\d{4})", text.strip())
    if not match:
        return text.strip()
    month = _MONTHS.get(match.group(1).lower())
    if not month:
        return text.strip()
    return f"{int(match.group(3)):04d}-{month:02d}-{int(match.group(2)):02d}"


def _num(value: str) -> float:
    return float(value.replace(",", ""))


def million_usd_zh(value: str) -> str:
    """Format a number that the filing already states in millions of USD."""
    amount = _num(value)
    yi = amount / 100.0
    if yi >= 1:
        shown = f"{yi:.3f}".rstrip("0").rstrip(".")
        return f"{shown} 亿美元"
    wan = amount * 100.0
    return f"{wan:,.0f} 万美元"


def billion_usd_zh(value: str) -> str:
    amount = _num(value)
    yi = amount * 10.0
    shown = f"{yi:.2f}".rstrip("0").rstrip(".")
    return f"{shown} 亿美元"


def money_zh(value: str, unit: str) -> str:
    if unit.startswith("billion"):
        return billion_usd_zh(value)
    return million_usd_zh(value)


def extract_facts(text: str) -> FilingFacts:
    flat = flatten(text)
    facts = FilingFacts()
    period = re.search(
        r"(?:During Period|from)\s+([A-Z][a-z]+ \d{1,2}, \d{4})\s+to\s+([A-Z][a-z]+ \d{1,2}, \d{4})",
        flat,
    )
    if period:
        facts.period_start = _iso_date(period.group(1))
        facts.period_end = _iso_date(period.group(2))

    bought = re.search(
        r"BTC Purchased \(1\).*?([\d,]+)\s+\$\s*([\d,.]+)\s+\$\s*([\d,]+)\s+([\d,]+)\s+\$\s*([\d,.]+)\s+\$\s*([\d,]+)",
        flat,
    )
    if bought:
        facts.btc_bought = bought.group(1)
        facts.buy_million = bought.group(2)
        facts.week_avg_price = bought.group(3)
        facts.btc_held = bought.group(4)
        facts.avg_cost = bought.group(6)

    repurchase = re.search(
        r"Shares Repurchased.*?STRC Stock \(1\)\s+(-|[\d,]+)\s+\$\s*(-|[\d,.]+)",
        flat,
    )
    if repurchase:
        facts.strc_known = True
        facts.strc_shares = repurchase.group(1)
        facts.strc_million = repurchase.group(2)

    reserve_use = re.search(r"used \$([\d,.]+) million of the USD Reserve", flat)
    if reserve_use:
        facts.reserve_used_million = reserve_use.group(1)

    balances = re.search(
        r"balances of the USD Reserve and USD Cash were \$([\d,.]+)\s+(billion|million)"
        r" and \$([\d,.]+)\s+(billion|million)",
        flat,
    )
    if balances:
        facts.usd_reserve = balances.group(1)
        facts.usd_reserve_unit = balances.group(2)
        facts.usd_cash = balances.group(3)
        facts.usd_cash_unit = balances.group(4)

    proceeds = re.search(
        r"\$([\d,.]+) million of the bitcoin purchases were made using net proceeds from MSTR Stock sales",
        flat,
    )
    if proceeds:
        facts.mstr_proceeds_million = proceeds.group(1)

    if re.search(r"did not sell any (?:of its )?bitcoins", flat, re.I):
        facts.btc_sold = ""
    else:
        sold = re.search(r"sold\s+([\d,]+)\s+bitcoins?", flat, re.I)
        if sold and _num(sold.group(1)) > 0:
            facts.btc_sold = sold.group(1)
    return facts


def _shares_zero(value: str) -> bool:
    return value.strip() in {"", "-", "0", "0.0"}


def attention_reasons(facts: FilingFacts, reserve_warn_million: float) -> list[str]:
    reasons: list[str] = []
    if facts.btc_sold:
        reasons.append("申报出售比特币")
    if facts.btc_bought and _num(facts.btc_bought) == 0:
        reasons.append("本周买入数量为 0")
    if facts.strc_known and (_shares_zero(facts.strc_shares) or _shares_zero(facts.strc_million)):
        reasons.append("本周未回购 STRC")
    if facts.reserve_used_million and _num(facts.reserve_used_million) >= reserve_warn_million:
        reasons.append("美元储备动用金额较高")
    return reasons


def render_facts(facts: FilingFacts) -> list[str]:
    lines: list[str] = []
    if facts.period_start and facts.period_end:
        lines.append(f"区间 {facts.period_start} 至 {facts.period_end}。")
    if facts.btc_sold:
        lines.append(f"申报出售 {facts.btc_sold} 枚比特币。")
    if facts.btc_bought:
        spent = million_usd_zh(facts.buy_million) if facts.buy_million else ""
        piece = f"买入 {facts.btc_bought} 枚比特币"
        if spent:
            piece += f"，花费约 {spent}"
        if facts.week_avg_price:
            piece += f"，本周均价 {facts.week_avg_price} 美元"
        lines.append(piece + "。")
    if facts.mstr_proceeds_million:
        lines.append(f"其中约 {million_usd_zh(facts.mstr_proceeds_million)}来自 MSTR 股票发行所得。")
    if facts.btc_held:
        held = f"累计持仓 {facts.btc_held} 枚"
        if facts.avg_cost:
            held += f"，累计均价 {facts.avg_cost} 美元"
        lines.append(held + "。")
    if facts.strc_known:
        if _shares_zero(facts.strc_shares) or _shares_zero(facts.strc_million):
            lines.append("本周未回购 STRC。")
        else:
            lines.append(
                f"回购 STRC {facts.strc_shares} 股，金额约 {million_usd_zh(facts.strc_million)}。"
            )
    if facts.reserve_used_million:
        lines.append(f"动用美元储备约 {million_usd_zh(facts.reserve_used_million)}支付优先股股息。")
    if facts.usd_reserve and facts.usd_cash:
        lines.append(
            "美元储备 "
            f"{money_zh(facts.usd_reserve, facts.usd_reserve_unit)}，美元现金 "
            f"{money_zh(facts.usd_cash, facts.usd_cash_unit)}。"
        )
    return lines
