from __future__ import annotations

import ctypes
import shutil
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import webview

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from automation import BrowserManager  # noqa: E402

TEMP = ROOT / "tests" / "_temp" / "background-render"

# 模拟新版 Rewards 的 Next.js 流式渲染：每日活动/日常任务卡片必须等
# requestAnimationFrame 回调触发后才会替换掉骨架屏。隐藏窗口的 rAF 会被
# Chromium 冻结，2.3.2 在“重启后已登录、不再弹出登录窗”的场景里就会一直停在骨架上。
RAF_PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>raf-render</title></head>
<body>
<section id="dailyset">
  <div class="react-aria-DisclosurePanel" id="panel"><div class="animate-pulse skeleton">加载中</div></div>
</section>
<section id="moreactivities">
  <div class="react-aria-DisclosurePanel" id="panel2"><div class="animate-pulse skeleton">加载中</div></div>
</section>
<script>
requestAnimationFrame(function () {
  requestAnimationFrame(function () {
    document.getElementById('panel').innerHTML = '<div class="card"><a href="/task/1" target="_blank"><h3>每日活动卡片</h3></a></div>';
    document.getElementById('panel2').innerHTML = '<div class="card"><a href="/task/2" target="_blank"><h3>日常任务卡片</h3></a></div>';
    document.documentElement.setAttribute('data-raf-rendered', 'yes');
  });
});
</script>
</body></html>
"""


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        payload = RAF_PAGE.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *_args) -> None:
        pass


def main() -> int:
    shutil.rmtree(TEMP, ignore_errors=True)
    TEMP.mkdir(parents=True)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    page_url = f"http://127.0.0.1:{server.server_port}/raf-page"

    stop_event = threading.Event()
    browser = BrowserManager(stop_event)
    master = webview.create_window("必应每日奖励", html="<html><body>background-render-test</body></html>", width=900, height=650)
    result = {"code": 1}

    user32 = ctypes.windll.user32
    GWL_EXSTYLE = -20

    def win_info() -> dict:
        hwnd = browser._window_handle()
        ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & 0xFFFFFFFF
        rect = browser.window.native.Bounds
        return {
            "hwnd": hwnd,
            "tool": bool(ex & 0x80),
            "app": bool(ex & 0x40000),
            "visible": bool(browser.window.native.Visible),
            "rect": (rect.X, rect.Y, rect.Width, rect.Height),
            "foreground": user32.GetForegroundWindow(),
        }

    def run() -> None:
        try:
            time.sleep(1.0)  # 让主窗口先出现在前台
            win = browser._ensure_window()
            time.sleep(0.8)
            info = win_info()
            assert info["visible"], info
            assert info["rect"][0] <= -20000 and info["rect"][1] <= -20000, info
            assert info["tool"] and not info["app"], info
            assert info["foreground"] != info["hwnd"], f"后台停靠不应抢走前台焦点: {info}"

            landed = browser.navigate(page_url, wait_selector="#dailyset", timeout=25)
            assert landed.startswith(page_url), landed
            deadline = time.monotonic() + 8
            rendered = None
            while time.monotonic() < deadline:
                rendered = browser.evaluate(
                    "({raf: document.documentElement.getAttribute('data-raf-rendered'),"
                    " vis: document.visibilityState,"
                    " panel: document.getElementById('panel').innerText})"
                )
                if isinstance(rendered, dict) and rendered.get("raf") == "yes":
                    break
                time.sleep(0.3)
            assert isinstance(rendered, dict) and rendered.get("raf") == "yes", f"rAF 卡片未渲染: {rendered}"
            assert rendered.get("vis") == "visible", rendered
            assert "每日活动卡片" in rendered.get("panel", ""), rendered
            text = browser.evaluate("document.body.innerText")
            assert "每日活动卡片" in text and "日常任务卡片" in text, text

            # 需要人工登录时应能回到屏幕中央并获得前台焦点
            browser._present_window()
            time.sleep(0.8)
            presented = win_info()
            assert presented["rect"][0] >= 0 and presented["rect"][1] >= 0, presented
            assert presented["foreground"] == presented["hwnd"], f"登录窗口未获得焦点: {presented}"

            # 登录结束后重新停靠回屏幕外，并把焦点还给之前的窗口
            browser._park_window()
            time.sleep(0.8)
            parked = win_info()
            assert parked["rect"][0] <= -20000 and parked["visible"], parked
            assert parked["foreground"] != parked["hwnd"], f"停靠后焦点仍在后台窗口: {parked}"

            # 停靠状态下再次导航，流式卡片仍能渲染（对应检测后再签到）
            browser.navigate(page_url + "?again=1", wait_selector="#dailyset", timeout=25)
            deadline = time.monotonic() + 8
            again = None
            while time.monotonic() < deadline:
                again = browser.evaluate("document.documentElement.getAttribute('data-raf-rendered')")
                if again == "yes":
                    break
                time.sleep(0.3)
            assert again == "yes", f"重新停靠后 rAF 卡片未渲染: {again}"

            print("BACKGROUND_RENDER_OK", {"parked": parked["rect"], "presented": presented["rect"]})
            result["code"] = 0
        except Exception:
            traceback.print_exc()
        finally:
            try:
                browser.shutdown()
            except Exception:
                pass
            time.sleep(0.3)
            for window in list(webview.windows):
                try:
                    window.destroy()
                except Exception:
                    pass

    threading.Thread(target=run, daemon=True).start()
    try:
        webview.start(gui="edgechromium", private_mode=False, storage_path=str(TEMP / "browser"))
    finally:
        server.shutdown()
        shutil.rmtree(TEMP, ignore_errors=True)
    return result["code"]


if __name__ == "__main__":
    raise SystemExit(main())