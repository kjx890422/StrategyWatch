"""Watch public Bitcoin addresses the user supplies. This program does not invent any."""

from __future__ import annotations

import re
from dataclasses import dataclass

_BECH32 = re.compile(r"^bc1[qpzry9x8gf2tvdw0s3jn54khce6mua7l]{11,87}$", re.I)
_BASE58 = re.compile(r"^[13][a-km-zA-HJ-NP-Z1-9]{25,39}$")
SATS = 100_000_000


@dataclass
class WatchedAddress:
    address: str
    label: str = ""
    source: str = ""


@dataclass
class ChainMove:
    txid: str
    address: str
    label: str
    source_note: str
    direction: str
    sats: int
    reason: str

    @property
    def btc_text(self) -> str:
        amount = self.sats / SATS
        if amount >= 1:
            return f"{amount:,.2f} BTC"
        return f"{amount:.4f} BTC"


def normalize_addresses(raw) -> list[WatchedAddress]:
    found: list[WatchedAddress] = []
    for item in raw or []:
        if isinstance(item, str):
            address = item.strip()
            label = ""
            source = ""
        elif isinstance(item, dict):
            address = str(item.get("address") or "").strip()
            label = str(item.get("label") or "").strip()
            source = str(item.get("source") or "").strip()
        else:
            continue
        if address:
            found.append(WatchedAddress(address=address, label=label, source=source))
    return found


def valid_address(address: str) -> bool:
    return bool(_BECH32.match(address) or _BASE58.match(address))


def net_flows(address: str, tx: dict) -> tuple[int, int]:
    incoming = 0
    outgoing = 0
    for vin in tx.get("vin") or []:
        prev = vin.get("prevout") or {}
        if prev.get("scriptpubkey_address") == address:
            outgoing += int(prev.get("value") or 0)
    for vout in tx.get("vout") or []:
        if vout.get("scriptpubkey_address") == address:
            incoming += int(vout.get("value") or 0)
    return incoming, outgoing


def balance_sats(info: dict | None) -> int | None:
    if not isinstance(info, dict):
        return None
    total = 0
    seen = False
    for key in ("chain_stats", "mempool_stats"):
        stats = info.get(key)
        if not isinstance(stats, dict):
            continue
        seen = True
        total += int(stats.get("funded_txo_sum") or 0) - int(stats.get("spent_txo_sum") or 0)
    return total if seen else None


def classify_transactions(
    watched: WatchedAddress,
    txs: list[dict],
    *,
    seen_txids: set[str],
    alert_btc: float,
    unusual_fraction: float,
    unusual_min_btc: float,
    balance_now: int | None,
) -> list[ChainMove]:
    alert_sats = int(alert_btc * SATS)
    unusual_min = int(unusual_min_btc * SATS)
    fresh = [tx for tx in txs if tx.get("txid") and tx["txid"] not in seen_txids]
    moves: list[ChainMove] = []
    use_fraction = balance_now is not None and len(fresh) == 1
    for tx in fresh:
        incoming, outgoing = net_flows(watched.address, tx)
        net_out = outgoing - incoming
        net_in = incoming - outgoing
        reason = ""
        direction = ""
        amount = 0
        if net_out >= alert_sats:
            direction, amount, reason = "转出", net_out, "大额转出"
        elif net_in >= alert_sats:
            direction, amount, reason = "转入", net_in, "大额转入"
        elif use_fraction and net_out >= unusual_min:
            balance_before = balance_now - incoming + outgoing
            if balance_before > 0 and net_out >= unusual_fraction * balance_before:
                direction, amount, reason = "转出", net_out, "大比例转出"
        elif use_fraction and net_in >= unusual_min:
            balance_before = max(balance_now - incoming + outgoing, 0)
            base = balance_before + net_in
            if base > 0 and net_in >= unusual_fraction * base:
                direction, amount, reason = "转入", net_in, "大比例转入"
        if not reason:
            continue
        moves.append(
            ChainMove(
                txid=tx["txid"],
                address=watched.address,
                label=watched.label,
                source_note=watched.source,
                direction=direction,
                sats=amount,
                reason=reason,
            )
        )
    return moves


def short_address(address: str) -> str:
    if len(address) <= 16:
        return address
    return f"{address[:8]}…{address[-4:]}"
