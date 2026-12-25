from __future__ import annotations

import argparse
import ctypes
import os
import sys
import time
from pathlib import Path

APP_ID = "ShanGui.BingRewardsDailyTask"


def resource_path(relative: str) -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS")) / relative
    return Path(__file__).resolve().parent / relative


def configure_windows() -> None:
    if os.name != "nt":
        return
    try:
        # PerMonitorV2: crisp text and correct resizing when moving between monitors.
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:
        pass


def already_running() -> bool:
    if os.name != "nt" or os.environ.get("BING_REWARDS_ALLOW_MULTIPLE") == "1":
        return False
    ctypes.windll.kernel32.CreateMutexW(None, False, r"Local\BingRewardsDailyTask_7F2A9C")
    return ctypes.windll.kernel32.GetLastError() == 183


def restore_existing_main_window() -> bool:
    if os.name != "nt":
        return False
    import win32gui

    handles = []
    def visit(handle, _):
        if win32gui.GetWindowText(handle) == "必应每日奖励":
            handles.append(handle)
    win32gui.EnumWindows(visit, None)
    if not handles:
        return False
    handle = handles[0]
    win32gui.ShowWindow(handle, 9)  # SW_RESTORE, also works for minimized/hidden main windows.
    win32gui.SetForegroundWindow(handle)
    return True


def close_stale_login_windows() -> bool:
    """Close only orphaned login windows left after the main window is gone."""
    if os.name != "nt":
        return False
    import win32gui

    handles = []
    def visit(handle, _):
        if win32gui.GetWindowText(handle) == "微软账号登录":
            handles.append(handle)
    win32gui.EnumWindows(visit, None)
    for handle in handles:
        win32gui.PostMessage(handle, 0x0010, 0, 0)  # WM_CLOSE
    return bool(handles)


def destroy_all_windows() -> None:
    import webview

    for item in list(webview.windows):
        try:
            item.destroy()
        except Exception:
            pass


def initial_window_size() -> tuple[int, int]:
    if os.name != "nt":
        return 960, 790
    try:
        class RECT(ctypes.Structure):
            _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

        work = RECT()
        if not ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(work), 0):
            return 960, 790
        scale = max(1.0, ctypes.windll.user32.GetDpiForSystem() / 96)
        max_width = int((work.right - work.left) / scale * 0.92)
        max_height = int((work.bottom - work.top) / scale * 0.92)
        return max(720, min(960, max_width)), max(600, min(760, max_height))
    except Exception:
        return 960, 790


def main() -> int:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--debug", action="store_true")
    # 多账号工作进程入口暂时停用，保留供后续恢复：
    # parser.add_argument("--worker", default="")
    # parser.add_argument("--action", choices=["run", "detect"], default="run")
    args, _ = parser.parse_known_args()
    configure_windows()
    # if args.worker:
    #     from worker import run_worker
    #     return run_worker(args.worker, args.action, str(resource_path("ui/assets/app-icon.ico")))
    if already_running():
        if restore_existing_main_window():
            return 0
        if close_stale_login_windows():
            time.sleep(0.6)  # Let the previous process release its WebView2 profile and mutex.
        else:
            ctypes.windll.user32.MessageBoxW(None, "程序正在启动或仍有后台任务，请稍后再试。", "必应每日奖励", 0x40)
            return 0

    import webview

    from api import AppApi
    from runner import TaskRunner
    from storage import Storage

    storage = Storage()
    # 多账号管理入口暂时停用，原实现保留在 accounts.py / worker.py：
    # from accounts import AccountManager
    # manager = AccountManager(storage.root)
    # api = AppApi(manager)
    runner = TaskRunner(storage)
    api = AppApi(runner)
    index = resource_path("ui/index.html")
    icon = resource_path("ui/assets/app-icon.ico")
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False
    width, height = initial_window_size()
    window = webview.create_window(
        "必应每日奖励",
        url=index.as_uri(),
        js_api=api,
        width=width,
        height=height,
        min_size=(720, 600),
        resizable=True,
        background_color="#F5F3FA",
        text_select=False,
    )
    if window is None:
        return 1
    closing = False

    def shutdown_application() -> None:
        nonlocal closing
        if closing:
            return
        closing = True
        api.shutdown()
        # A hidden task/login WebView2 window must not outlive the main window;
        # otherwise the process and its single-instance mutex remain behind.
        destroy_all_windows()

    window.events.closed += shutdown_application
    try:
        webview.start(
            gui="edgechromium",
            debug=args.debug,
            private_mode=False,
            storage_path=str(storage.browser_dir),
            icon=str(icon),
        )
    except Exception as exc:
        if os.name == "nt":
            ctypes.windll.user32.MessageBoxW(
                None,
                f"程序界面启动失败。请确认系统已安装 Edge WebView2 运行时。\n\n{type(exc).__name__}: {exc}",
                "必应每日奖励",
                0x10,
            )
        return 1
    finally:
        shutdown_application()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
