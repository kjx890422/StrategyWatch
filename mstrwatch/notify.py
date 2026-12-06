"""Windows toast, local UTF-8 log, and optional Telegram / webhook / email."""

from __future__ import annotations

import json
import logging
import smtplib
import sys
from dataclasses import dataclass
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path
from typing import Callable

import httpx

log = logging.getLogger("mstrwatch")


@dataclass
class Alert:
    source: str
    title: str
    body: str
    url: str
    important: bool = False
    toast_body: str = ""


def clip_with_link(text: str, url: str, limit: int = 500) -> str:
    link = (url or "").strip()
    compact = " ".join((text or "").split())
    if not link:
        return compact[:limit]
    room = limit - len(link) - 1
    if room < 24:
        return link[:limit]
    return compact[:room].rstrip() + "\n" + link


class Notifier:
    def __init__(self, cfg: dict, log_path: Path, *, echo: bool = True):
        self.cfg = cfg
        self.log_path = Path(log_path)
        self.echo = echo
        self._tray: Callable[[str, str], None] | None = None
        self.log_path.parent.mkdir(parents=True, exist_ok=True)

    def set_tray(self, fn: Callable[[str, str], None] | None) -> None:
        self._tray = fn

    def send(self, alert: Alert) -> None:
        line = self.format_line(alert)
        with self.log_path.open("a", encoding="utf-8") as handle:
            handle.write(line)
        self._toast(alert)
        self._telegram(alert)
        self._webhook(alert)
        self._email(alert)

    @staticmethod
    def format_line(alert: Alert) -> str:
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        body = alert.body.replace("\t", " ").replace("\r", " ").replace("\n", " | ")
        title = alert.title.replace("\t", " ")
        return f"{stamp}\t{alert.source}\t{title}\t{body}\t{alert.url}\n"

    def _toast(self, alert: Alert) -> None:
        message = clip_with_link(alert.toast_body or alert.body, alert.url)
        if self._tray is not None:
            try:
                self._tray(message, alert.title)
                return
            except Exception:
                log.exception("托盘通知失败，改用系统通知。")
        if sys.platform.startswith("win"):
            try:
                from winotify import Notification

                toast = Notification(
                    app_id="StrategyWatch",
                    title=alert.title[:64],
                    msg=message[:450],
                    duration="long",
                )
                if alert.url:
                    toast.add_actions(label="打开链接", launch=alert.url)
                toast.show()
                return
            except Exception:
                log.exception("Windows 通知失败。提醒已写入日志。")
        if self.echo:
            print(f"[提醒] {alert.title}\n{message}", flush=True)

    def _telegram(self, alert: Alert) -> None:
        token = str(self.cfg.get("telegram", {}).get("bot_token") or "").strip()
        chat = str(self.cfg.get("telegram", {}).get("chat_id") or "").strip()
        if not token or not chat:
            return
        text = f"{alert.title}\n{alert.body}\n{alert.url}"
        url = f"https://api.telegram.org/bot{token}/sendMessage"
        try:
            httpx.post(
                url,
                json={"chat_id": chat, "text": text[:4000], "disable_web_page_preview": False},
                timeout=15,
            )
        except Exception as exc:
            log.warning("Telegram 发送失败：%s", type(exc).__name__)

    def _webhook(self, alert: Alert) -> None:
        url = str(self.cfg.get("webhook", {}).get("url") or "").strip()
        if not url:
            return
        payload = {
            "title": alert.title,
            "body": alert.body,
            "url": alert.url,
            "source": alert.source,
            "important": alert.important,
        }
        try:
            httpx.post(url, json=payload, timeout=15)
        except Exception as exc:
            log.warning("Webhook 发送失败：%s", type(exc).__name__)

    def _email(self, alert: Alert) -> None:
        mail = self.cfg.get("email") or {}
        host = str(mail.get("smtp_host") or "").strip()
        user = str(mail.get("smtp_user") or "").strip()
        password = str(mail.get("smtp_password") or "").strip()
        sender = str(mail.get("mail_from") or "").strip()
        recipient = str(mail.get("mail_to") or "").strip()
        if not all((host, user, password, sender, recipient)):
            return
        message = EmailMessage()
        message["Subject"] = alert.title
        message["From"] = sender
        message["To"] = recipient
        message.set_content(f"{alert.body}\n{alert.url}\n")
        try:
            with smtplib.SMTP(host, int(mail.get("smtp_port") or 587), timeout=20) as smtp:
                if mail.get("use_tls", True):
                    smtp.starttls()
                smtp.login(user, password)
                smtp.send_message(message)
        except Exception as exc:
            log.warning("邮件发送失败：%s", type(exc).__name__)


def write_status(path: Path, status: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(status, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
