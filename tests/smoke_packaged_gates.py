from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
from pathlib import Path

from pywinauto import Desktop

ROOT = Path(__file__).resolve().parents[1]
EXE = ROOT / "release" / "微软必应奖励每日任务程序.exe"
CASE = sys.argv[1]
EXPECTED = {
    "smoke-unlogged": {
        "enabled": {"登录账号": True, "检测连通性": False, "一键签到": False},
        "texts": ["未登录", "请先登录账号"],
    },
    "smoke-pending": {
        "enabled": {"已登录": False, "检测连通性": True, "一键签到": False},
        "texts": ["待检测", "请先检测连通性"],
    },
    "smoke-ready": {
        "enabled": {"已登录": False, "检测连通性": True, "一键签到": True},
        "texts": ["已连接", "57/60"],
    },
}[CASE]


def main() -> int:
    env = os.environ.copy()
    env["BING_REWARDS_DATA_DIR"] = str(ROOT / "tests" / "_temp" / CASE)
    process = subprocess.Popen([str(EXE)], env=env)
    try:
        win = Desktop(backend="uia").window(title="必应每日奖励")
        win.wait("visible", timeout=35)
        time.sleep(4.5)
        texts = [item.window_text() for item in win.descendants() if item.window_text()]
        joined = "\n".join(texts)
        for expected in EXPECTED["texts"]:
            assert expected in joined, (CASE, expected, joined)
        buttons = {item.window_text(): item for item in win.descendants(control_type="Button")}
        states = {name: bool(buttons[name].is_enabled()) for name in EXPECTED["enabled"]}
        assert states == EXPECTED["enabled"], (CASE, states, EXPECTED["enabled"])
        print("PACKAGED_GATE_OK", CASE, states)
        ctypes.windll.user32.SendMessageW(win.handle, 0x0010, 0, 0)
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            pass
        return 0
    finally:
        if process.poll() is None:
            process.wait(timeout=8)


if __name__ == "__main__":
    raise SystemExit(main())