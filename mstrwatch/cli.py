"""Command line: tray loop, one cycle, drill, start and stop."""

from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import threading
from pathlib import Path

from mstrwatch.config import ensure_config, load_config
from mstrwatch.http_client import HttpClient
from mstrwatch.notify import Notifier
from mstrwatch.service import Service, run_simulation
from mstrwatch.state import State

log = logging.getLogger("mstrwatch")


def app_root() -> Path:
    env = os.environ.get("MSTRWATCH_ROOT")
    if env:
        return Path(env)
    cwd = Path.cwd()
    if (cwd / "config.example.yaml").exists() or (cwd / "run.pyw").exists():
        return cwd
    return Path(__file__).resolve().parent.parent


def setup_logging(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    root.handlers.clear()
    root.setLevel(logging.INFO)
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    file_handler = logging.FileHandler(path, encoding="utf-8")
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)
    if sys.stderr is not None:
        stream = logging.StreamHandler()
        stream.setFormatter(formatter)
        root.addHandler(stream)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


def pid_path(root: Path) -> Path:
    return root / "data" / "mstrwatch.pid"


def process_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def acquire_pid(root: Path) -> None:
    path = pid_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        try:
            old = int(path.read_text(encoding="utf-8").strip())
        except ValueError:
            old = 0
        if process_alive(old):
            raise SystemExit(f"盯盘已在运行（进程 {old}）。要关掉它，运行 stop.bat。")
    path.write_text(str(os.getpid()), encoding="utf-8")


def release_pid(root: Path) -> None:
    path = pid_path(root)
    try:
        if path.exists() and path.read_text(encoding="utf-8").strip() == str(os.getpid()):
            path.unlink()
    except OSError:
        pass


def stop_running(root: Path) -> int:
    path = pid_path(root)
    if not path.exists():
        print("没有找到正在运行的盯盘进程。")
        return 0
    try:
        pid = int(path.read_text(encoding="utf-8").strip())
    except ValueError:
        path.unlink(missing_ok=True)
        print("进程记录已损坏，已清掉。")
        return 0
    if not process_alive(pid):
        path.unlink(missing_ok=True)
        print("进程已经不在了。")
        return 0
    if sys.platform.startswith("win"):
        import subprocess

        subprocess.run(["taskkill", "/PID", str(pid), "/F"], check=False)
    else:
        os.kill(pid, signal.SIGTERM)
    print(f"已请求退出进程 {pid}。")
    return 0


def startup_folder() -> Path:
    override = os.environ.get("MSTRWATCH_STARTUP_DIR")
    if override:
        return Path(override)
    appdata = os.environ.get("APPDATA")
    if not appdata:
        raise SystemExit("找不到 APPDATA，无法写入开机启动目录。")
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def install_autostart(root: Path) -> int:
    if not sys.platform.startswith("win") and not os.environ.get("MSTRWATCH_STARTUP_DIR"):
        print("开机自启脚本只在 Windows 上写入启动文件夹。")
        return 1
    pythonw = root / ".venv" / "Scripts" / "pythonw.exe"
    if not pythonw.exists():
        current = Path(sys.executable)
        pythonw = current.with_name("pythonw.exe") if current.name.lower() == "python.exe" else current
    folder = startup_folder()
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / "StrategyWatch.vbs"
    root_text = str(root)
    pythonw_text = str(pythonw)
    run_text = str(root / "run.pyw")
    script = (
        'Set sh = CreateObject("Wscript.Shell")\r\n'
        f'sh.CurrentDirectory = "{root_text}"\r\n'
        f'sh.Run """{pythonw_text}"" ""{run_text}""", 0, False\r\n'
    )
    target.write_text(script, encoding="utf-8")
    print(f"已写入开机启动：{target}")
    print("下次登录 Windows 后会自动运行。退出请用托盘菜单或 stop.bat。")
    return 0


def remove_autostart() -> int:
    if not sys.platform.startswith("win") and not os.environ.get("MSTRWATCH_STARTUP_DIR"):
        print("这台电脑不是 Windows。")
        return 1
    target = startup_folder() / "StrategyWatch.vbs"
    if target.exists():
        target.unlink()
        print(f"已删除开机启动：{target}")
    else:
        print("启动文件夹里没有 StrategyWatch.vbs。")
    return 0


def build_service(root: Path, *, echo: bool = True) -> Service:
    cfg_path = ensure_config(root)
    cfg = load_config(cfg_path)
    user_agent = str(cfg["http"]["sec_user_agent"])
    if "please-set-your-email" in user_agent or "@" not in user_agent:
        log.warning("SEC User-Agent 仍是占位邮箱。请在 config.yaml 里换成你自己的邮箱，否则 sec.gov 可能返回 403。")
    state = State(root / "data" / "state.json")
    notifier = Notifier(cfg, root / "data" / "alerts.log", echo=echo)
    client = HttpClient(
        timeout=float(cfg["http"]["timeout_seconds"]),
        retries=int(cfg["http"]["retries"]),
        sec_user_agent=user_agent,
        browser_user_agent=str(cfg["http"]["browser_user_agent"]),
    )
    return Service(root, cfg, state, notifier, client)


def simulate(root: Path) -> int:
    cfg = load_config(ensure_config(root))
    state = State(root / "data" / "simulate-state.json")
    notifier = Notifier(cfg, root / "data" / "alerts.log", echo=True)
    first, second = run_simulation(root, cfg, state, notifier)
    print(f"第一次轮询：提醒 {first} 条")
    print(f"第二次轮询：提醒 {second} 条")
    print(f"日志：{root / 'data' / 'alerts.log'}")
    if first == 1 and second == 0:
        print("演练通过：同一条备案只提醒一次。")
        return 0
    if first == 0 and second == 0:
        print("这条演练备案已经提醒过。要再看一次弹窗，删除 data\\simulate-state.json 后重跑。")
        return 0
    print("演练结果和预期不一致，请查看 data\\app.log。")
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Strategy / STRC 本地盯盘")
    parser.add_argument("--once", action="store_true", help="检查一轮后退出")
    parser.add_argument("--no-tray", action="store_true", help="只在控制台运行，不显示托盘")
    parser.add_argument("--simulate", action="store_true", help="用录好的 8-K 演练一次提醒")
    parser.add_argument("--stop", action="store_true", help="退出正在运行的盯盘")
    parser.add_argument("--install-autostart", action="store_true", help="登录 Windows 时自动运行")
    parser.add_argument("--remove-autostart", action="store_true", help="取消登录自动运行")
    args = parser.parse_args(argv)

    root = app_root()
    os.chdir(root)
    (root / "data").mkdir(parents=True, exist_ok=True)
    setup_logging(root / "data" / "app.log")

    if args.stop:
        return stop_running(root)
    if args.install_autostart:
        return install_autostart(root)
    if args.remove_autostart:
        return remove_autostart()
    if args.simulate:
        return simulate(root)

    acquire_pid(root)
    service = build_service(root, echo=True)

    try:
        import atexit

        atexit.register(release_pid, root)
        if args.once:
            service.run_all_once()
            for watcher in service.watchers:
                print(f"{watcher.name}: {watcher.last_note}")
            return 0
        stop = threading.Event()
        wake = threading.Event()
        use_tray = sys.platform.startswith("win") and not args.no_tray
        if use_tray:
            from mstrwatch.tray import run_tray

            def on_drill() -> None:
                cfg = service.cfg
                drill_state = State(root / "data" / "simulate-state.json")
                first, second = run_simulation(root, cfg, drill_state, service.notifier)
                log.info("演练提醒 %s 条，复查 %s 条", first, second)

            run_tray(root, service, stop, wake, on_drill)
            return 0
        log.info("以控制台方式运行。Ctrl+C 退出。")
        try:
            service.run_forever(stop, wake)
        except KeyboardInterrupt:
            stop.set()
        return 0
    finally:
        service.client.close()
        release_pid(root)
