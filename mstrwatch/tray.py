"""System-tray icon. Imports pystray only when the tray actually starts."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from pathlib import Path


def make_icon_image():
    from PIL import Image, ImageDraw

    image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((2, 2, 62, 62), radius=14, fill=(24, 24, 27, 255))
    draw.ellipse((16, 16, 48, 48), fill=(247, 147, 26, 255))
    return image


def open_path(path: Path) -> None:
    target = str(path)
    if sys.platform.startswith("win"):
        os.startfile(target)  # type: ignore[attr-defined]
        return
    opener = "open" if sys.platform == "darwin" else "xdg-open"
    subprocess.Popen([opener, target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def run_tray(root: Path, service, stop: threading.Event, wake: threading.Event, on_drill) -> None:
    import pystray

    icon_image = make_icon_image()

    def check_now(_icon, _item) -> None:
        service.request_now()
        wake.set()

    def drill(_icon, _item) -> None:
        on_drill()

    def show_log(_icon, _item) -> None:
        open_path(root / "data" / "alerts.log")

    def show_config(_icon, _item) -> None:
        open_path(root / "config.yaml")

    def quit_app(icon, _item) -> None:
        stop.set()
        wake.set()
        icon.stop()

    menu = pystray.Menu(
        pystray.MenuItem("立即检查", check_now),
        pystray.MenuItem("演练一条 8-K 提醒", drill),
        pystray.MenuItem("打开提醒日志", show_log),
        pystray.MenuItem("打开配置", show_config),
        pystray.MenuItem("退出", quit_app),
    )
    icon = pystray.Icon("StrategyWatch", icon_image, "Strategy 盯盘", menu)

    def tray_notify(message: str, title: str) -> None:
        icon.notify(message, title)

    service.notifier.set_tray(tray_notify)

    def setup(_icon) -> None:
        worker = threading.Thread(target=service.run_forever, args=(stop, wake), name="mstrwatch", daemon=True)
        worker.start()

    icon.run(setup=setup)
