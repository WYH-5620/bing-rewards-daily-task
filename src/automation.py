from __future__ import annotations

import json
import logging
import os
import threading
import time
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

import webview

from rewards_status import RewardsStatusError, parse_rewards_snapshot

log = logging.getLogger("bing_rewards")
ProgressCallback = Callable[..., None]

DASHBOARD_URL = "https://rewards.bing.com/dashboard"
EARN_URL = "https://rewards.bing.com/earn"
APP_AUTHORIZE_URL = (
    "https://login.live.com/oauth20_authorize.srf?client_id=0000000040170455"
    "&response_type=code&scope=service::prod.rewardsplatform.microsoft.com::MBI_SSL"
    "&redirect_uri=https://login.live.com/oauth20_desktop.srf"
)


class TaskStopped(Exception):
    pass


class LoginRequired(Exception):
    pass


def is_login_url(url: str) -> bool:
    host = (urlparse(url or "").hostname or "").lower()
    return host in {"login.live.com", "login.microsoftonline.com", "account.live.com"}


SCANNER_FUNCTION = r"""
function scanRewardsTasks(kind) {
    const container = kind === 'daily'
        ? (document.querySelector('#dailyset') || document.querySelector('section[id*="dailyset"]') || document.querySelector('[data-section="dailyset"]'))
        : (document.querySelector('#moreactivities') || document.querySelector('section[id*="moreactivities"]') || document.querySelector('[id*="moreActivities"]') || document.querySelector('[id*="more-activities"]'));
    if (!container) return { found: false, tasks: [], url: location.href };
    const selector = kind === 'daily'
        ? 'a[href], [role="button"], .card, [class*="card"]'
        : 'a[href][target="_blank"], a[href], [role="button"]';
    const allNodes = Array.from(container.querySelectorAll(selector));
    // Prefer the actual anchor when a card and its inner link both match the selector.
    const nodes = allNodes.filter(element => {
        if (element.tagName !== 'A' && allNodes.some(other => other.tagName === 'A' && element.contains(other))) return false;
        if (element.tagName === 'A' && allNodes.some(other => other !== element && other.tagName === 'A' && other.contains(element))) return false;
        return true;
    });
    const tasks = [];
    const elements = new Map();
    const seen = new Set();
    const clean = value => String(value || '').replace(/\s+/g, ' ').trim();
    for (const element of nodes) {
        const text = clean(element.innerText || element.textContent);
        if (text.length < 2) continue;
        const hrefRaw = element.getAttribute('href') || '';
        if (hrefRaw === '/earn' || hrefRaw.startsWith('#') || /^javascript:\s*void/i.test(hrefRaw)) continue;
        let href = '';
        try { href = hrefRaw ? new URL(hrefRaw, location.href).href : ''; } catch (_) {}
        const titleNode = element.querySelector('h3, h4, [class*="title"], [class*="Title"]');
        const title = clean((titleNode && titleNode.textContent) || element.getAttribute('aria-label') || text.split('\n')[0]).slice(0, 100) || text.slice(0, 80);
        const aria = element.getAttribute('aria-label') || '';
        const hasCompleteClass = Boolean(element.querySelector('[class*="completed"], [class*="Completed"], [class*="is-complete"], [class*="isComplete"], [class*="done"], [class*="Done"]'));
        const completed = /已完成|已领取|\bcompleted\b|\bdone\b|✓|✔/i.test(text) || /已完成|\bcompleted\b/i.test(aria) || hasCompleteClass;
        const locked = /已锁定|\blocked\b/i.test(text + ' ' + aria) || Boolean(element.querySelector('[class*="lock"]')) || element.getAttribute('aria-disabled') === 'true';
        const pointsMatch = text.match(/\+\s*(\d{1,5})/) || (element.innerHTML || '').match(/\+\s*(\d{1,5})/);
        const points = pointsMatch ? parseInt(pointsMatch[1], 10) : 0;
        const progressMatch = text.match(/(\d{1,3})\s*\/\s*(\d{1,4})/);
        const progressIncomplete = Boolean(progressMatch && progressMatch[1] !== progressMatch[2]);
        if (!completed && kind === 'earn' && points <= 0) continue;
        if (!completed && kind === 'daily' && points <= 0 && !progressIncomplete && !href.includes('task')) continue;
        const key = title + '|' + (href || text.slice(0, 100));
        if (seen.has(key)) {
            if (element.tagName === 'A') elements.set(key, element);
            continue;
        }
        seen.add(key);
        elements.set(key, element);
        tasks.push({ key, title, href, points, completed, locked, text: text.slice(0, 180) });
    }
    window.__bingRewardsTaskElements = elements;
    return { found: true, tasks, url: location.href };
}
"""


class BrowserManager:
    def __init__(self, stop_event: threading.Event, login_callback: Callable[[bool], None] | None = None) -> None:
        self.stop_event = stop_event
        self.login_callback = login_callback or (lambda required: None)
        self.window: Any = None
        self._lock = threading.RLock()

    def _ensure_window(self) -> Any:
        with self._lock:
            if self.stop_event.is_set():
                raise TaskStopped()
            if self.window is not None and not self.window.events.closed.is_set():
                return self.window
            self.window = None
            self.window = webview.create_window(
                "微软账号登录",
                url="about:blank",
                width=1060,
                height=760,
                min_size=(760, 560),
                hidden=True,
                focus=False,
                background_color="#F7F5FC",
            )
            if self.window is None:
                raise RuntimeError("无法创建后台浏览器窗口")
            self.window.events.initialized.wait(25)
            return self.window

    @staticmethod
    def _check_window_open(window: Any) -> None:
        if window.events.closed.is_set():
            raise LoginRequired("登录窗口已关闭，请重新开始")

    def evaluate(self, script: str) -> Any:
        return self._ensure_window().evaluate_js(script)

    def current_url(self) -> str:
        try:
            return self._ensure_window().get_current_url() or ""
        except Exception:
            return ""

    def navigate(self, url: str, wait_selector: str | None = None, timeout: float = 35) -> str:
        window = self._ensure_window()
        window.load_url(url)
        deadline = time.monotonic() + timeout
        time.sleep(0.45)
        last_url = url
        while time.monotonic() < deadline:
            self._check_window_open(window)
            if self.stop_event.is_set():
                raise TaskStopped()
            try:
                last_url = window.get_current_url() or url
                ready = window.evaluate_js("document.readyState")
                if ready in {"interactive", "complete"}:
                    if wait_selector:
                        found = window.evaluate_js(f"Boolean(document.querySelector({json.dumps(wait_selector)}))")
                        if found:
                            return last_url
                    else:
                        return last_url
                if wait_selector and is_login_url(last_url):
                    return last_url
            except Exception as exc:
                log.info("后台页面读取重试：%s", type(exc).__name__)
            time.sleep(0.55)
        if wait_selector:
            raise TimeoutError(f"页面加载超时：{url}")
        return last_url

    def _selector_exists(self, selector: str) -> bool:
        try:
            return bool(self.evaluate(f"Boolean(document.querySelector({json.dumps(selector)}))"))
        except Exception:
            return False

    def _fetch_rewards_snapshot_once(self) -> dict[str, Any]:
        test_origin = os.environ.get("BING_REWARDS_STATUS_ORIGIN", "").rstrip("/")
        host = (urlparse(self.current_url()).hostname or "").lower()
        if test_origin:
            if not self.current_url().startswith(test_origin):
                self.navigate(test_origin + "/", timeout=30)
            endpoint = test_origin + "/rewards/panelflyout/getuserinfo?channel=BingFlyout&partnerId=BingRewards"
        else:
            if host not in {"www.bing.com", "cn.bing.com"}:
                self.navigate("https://www.bing.com/", timeout=30)
            endpoint = "/rewards/panelflyout/getuserinfo?channel=BingFlyout&partnerId=BingRewards"
        script = r"""
window.__rewardsStatusResult = null;
fetch(__REWARDS_STATUS_ENDPOINT__, {
    credentials: 'same-origin',
    headers: { 'Accept': 'application/json' }
}).then(async response => {
    let data = null;
    try { data = await response.json(); } catch (_) {}
    window.__rewardsStatusResult = { status: response.status, data };
}).catch(error => {
    window.__rewardsStatusResult = { status: 0, error: String(error) };
});
true;
""".replace("__REWARDS_STATUS_ENDPOINT__", json.dumps(endpoint))
        window = self._ensure_window()
        self.evaluate(script)
        deadline = time.monotonic() + 16
        while time.monotonic() < deadline:
            self._check_window_open(window)
            if self.stop_event.is_set():
                raise TaskStopped()
            result = self.evaluate("window.__rewardsStatusResult")
            if isinstance(result, dict):
                if result.get("status") != 200 or not isinstance(result.get("data"), dict):
                    raise RewardsStatusError("network", "账号状态接口连接失败")
                return parse_rewards_snapshot(result["data"])
            time.sleep(0.45)
        raise RewardsStatusError("network", "账号状态接口响应超时")

    def get_rewards_snapshot(self, interactive: bool = True) -> dict[str, Any]:
        if not interactive:
            return self._fetch_rewards_snapshot_once()
        window = self._ensure_window()
        start_url = os.environ.get("BING_REWARDS_LOGIN_URL", DASHBOARD_URL)
        test_origin = os.environ.get("BING_REWARDS_STATUS_ORIGIN", "").rstrip("/")
        allowed_hosts = {"www.bing.com", "cn.bing.com", "rewards.bing.com", "bing.com"}
        if test_origin:
            allowed_hosts.add((urlparse(test_origin).hostname or "").lower())
        self.login_callback(True)
        try:
            # Open the Rewards page directly (not Bing homepage). If the profile is
            # not signed in, Microsoft redirects this same window to its login page;
            # after sign-in it redirects back and we can verify the session.
            try:
                self.navigate(start_url, timeout=25)
            except TimeoutError:
                pass
            try:
                window.show()
                window.restore()
            except Exception:
                self._check_window_open(window)
            deadline = time.monotonic() + 300
            if self.stop_event.wait(1.5):
                raise TaskStopped()
            bing_hosts = {"www.bing.com", "cn.bing.com", "bing.com"}
            settled = False
            allowed_since: float | None = None
            while not self.stop_event.is_set() and time.monotonic() < deadline:
                self._check_window_open(window)
                current = self.current_url()
                host = (urlparse(current).hostname or "").lower()
                if host in allowed_hosts:
                    if host in bing_hosts or self._rewards_page_ready():
                        settled = True
                        break
                    if allowed_since is None:
                        allowed_since = time.monotonic()
                    elif time.monotonic() - allowed_since >= 5:
                        settled = True
                        break
                else:
                    allowed_since = None
                time.sleep(1.0)
            if not settled:
                if self.stop_event.is_set():
                    raise TaskStopped()
                raise RewardsStatusError("network", "登录等待超时，请重新点击登录账号")

            # Never keep navigating the visible window between Rewards and Bing.
            # Once login has redirected back, hide it and verify the session in the
            # background; cookies may need a few seconds to settle across domains.
            window.hide()
            verify_deadline = time.monotonic() + 25
            last_error: Exception | None = None
            while not self.stop_event.is_set() and time.monotonic() < verify_deadline:
                self._check_window_open(window)
                try:
                    snapshot = self._fetch_rewards_snapshot_once()
                    if snapshot.get("connected"):
                        return snapshot
                except RewardsStatusError as exc:
                    if exc.reason not in {"nosession", "network"}:
                        raise
                    last_error = exc
                if self.stop_event.wait(1.5):
                    raise TaskStopped()
            if self.stop_event.is_set():
                raise TaskStopped()
            if isinstance(last_error, RewardsStatusError) and last_error.reason == "nosession":
                raise RewardsStatusError("network", "登录已完成，但账号状态尚未同步，请稍后重新点击登录账号")
            raise RewardsStatusError("network", "登录后未能读取账号状态，请检查网络后重试")
        finally:
            self.login_callback(False)
            try:
                window.hide()
            except Exception:
                pass

    def _rewards_page_ready(self) -> bool:
        try:
            return bool(self.evaluate(
                "Boolean(document.querySelector('#dailyset, section[id*=\"dailyset\"], [data-section=\"dailyset\"]'))"
            ))
        except Exception:
            return False

    def ensure_rewards_login(self, page_url: str, container_selector: str) -> None:
        """Open a Rewards page inside tasks without ever popping a login window."""
        try:
            self.navigate(page_url, wait_selector=container_selector, timeout=28)
        except TimeoutError:
            pass
        if self._selector_exists(container_selector):
            self._ensure_window().hide()
            self.login_callback(False)
            return
        current = self.current_url()
        lowered = current.lower()
        if is_login_url(current) or "login" in lowered or "signin" in lowered:
            raise LoginRequired("登录状态已失效，请重新登录账号并检测连通性")
        raise RuntimeError("任务页面未正常加载，请检查网络后重试")

    def _wait_for_human_login(self, container_selector: str | None = None, app_auth: bool = False) -> str | None:
        window = self._ensure_window()
        self.login_callback(True)
        window.show()
        window.restore()
        log.info("需要用户完成微软登录或页面验证")
        try:
            while not self.stop_event.is_set():
                self._check_window_open(window)
                if app_auth:
                    code = self._auth_code_from_url(self.current_url())
                    if code:
                        window.hide()
                        return code
                elif container_selector and self._selector_exists(container_selector):
                    window.hide()
                    return None
                time.sleep(0.8)
            raise TaskStopped()
        finally:
            self.login_callback(False)
            try:
                window.hide()
            except Exception:
                pass

    @staticmethod
    def _auth_code_from_url(url: str) -> str:
        try:
            parsed = urlparse(url or "")
            if parsed.hostname == "login.live.com" and parsed.path == "/oauth20_desktop.srf":
                return parse_qs(parsed.query).get("code", [""])[0]
        except Exception:
            pass
        return ""

    def authorize_app(self, interactive: bool = False) -> str:
        window = self._ensure_window()
        try:
            self.navigate(APP_AUTHORIZE_URL, timeout=25)
        except TimeoutError:
            pass
        deadline = time.monotonic() + 18
        while time.monotonic() < deadline and not self.stop_event.is_set():
            self._check_window_open(window)
            code = self._auth_code_from_url(self.current_url())
            if code:
                window.hide()
                return code
            time.sleep(0.6)
        if self.stop_event.is_set():
            raise TaskStopped()
        if not interactive:
            raise LoginRequired("APP 授权已失效，请先点击登录账号重新授权")
        code = self._wait_for_human_login(app_auth=True)
        if not code:
            raise LoginRequired("未获取到 APP 授权码")
        return code

    def shutdown(self) -> None:
        if self.window is not None:
            try:
                self.window.hide()
            except Exception:
                pass


class RewardsTasks:
    def __init__(
        self,
        browser: BrowserManager,
        stop_event: threading.Event,
        dwell_getter: Callable[[], int] | None = None,
    ) -> None:
        self.browser = browser
        self.stop_event = stop_event
        self.dwell_getter = dwell_getter or (lambda: 2)

    @staticmethod
    def _config(kind: str) -> tuple[str, str, str]:
        if kind == "daily":
            return DASHBOARD_URL, "#dailyset, section[id*='dailyset'], [data-section='dailyset']", "每日活动"
        return EARN_URL, "#moreactivities, section[id*='moreactivities'], [id*='moreActivities'], [id*='more-activities']", "日常任务"

    def scan(self, kind: str) -> dict[str, Any]:
        script = f"(() => {{ const scanner = {SCANNER_FUNCTION}; return scanner({json.dumps(kind)}); }})()"
        result = self.browser.evaluate(script)
        if not isinstance(result, dict):
            raise RuntimeError("任务页面解析失败")
        return result

    def scan_with_wait(self, kind: str, timeout: float = 20) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        result: dict[str, Any] = {"found": False, "tasks": []}
        while time.monotonic() < deadline:
            if self.stop_event.is_set():
                raise TaskStopped()
            result = self.scan(kind)
            if result.get("found") and result.get("tasks"):
                return result
            if self.stop_event.wait(0.7):
                raise TaskStopped()
        label = "每日活动" if kind == "daily" else "日常任务"
        if not result.get("found"):
            raise RuntimeError(f"未找到{label}区域，页面结构可能已变化")
        raise RuntimeError(f"{label}卡片未加载，请稍后重试")

    def click(self, kind: str, key: str) -> bool:
        script = f"""
(() => {{
    const scanner = {SCANNER_FUNCTION};
    scanner({json.dumps(kind)});
    const map = window.__bingRewardsTaskElements;
    const element = map && map.get({json.dumps(key)});
    if (!element) return false;
    const target = element.tagName === 'A' ? element : (element.querySelector('a[href]') || element);
    target.scrollIntoView({{ block: 'center' }});
    target.click();
    return true;
}})()
"""
        return bool(self.browser.evaluate(script))

    @staticmethod
    def _counts(kind: str, tasks: list[dict[str, Any]]) -> tuple[int, int, list[dict[str, Any]]]:
        incomplete = [task for task in tasks if not task.get("completed") and not task.get("locked")]
        if kind == "daily":
            total = max(3, len(tasks))
            current = max(0, total - len(incomplete))
        else:
            total = len(tasks)
            current = sum(1 for task in tasks if task.get("completed"))
        return min(current, total), total, incomplete

    def run(self, kind: str, progress: ProgressCallback) -> None:
        page_url, selector, label = self._config(kind)
        progress(status="running", current=0, total=0, text=f"正在打开{label}")
        self.browser.ensure_rewards_login(page_url, selector)
        result = self.scan_with_wait(kind)
        current, total, incomplete = self._counts(kind, result["tasks"])
        progress(status="running", current=current, total=total, text=f"已确认 {current}/{total} 项")
        attempts: dict[str, int] = {}
        max_rounds = max(8, len(incomplete) * 3 + 3)
        for _ in range(max_rounds):
            if self.stop_event.is_set():
                raise TaskStopped()
            candidates = [task for task in incomplete if attempts.get(task["key"], 0) < 2]
            if not candidates:
                break
            task = candidates[0]
            attempts[task["key"]] = attempts.get(task["key"], 0) + 1
            progress(
                status="running",
                current=current,
                total=total,
                text=f"正在处理：{task.get('title') or label}",
            )
            if not self.click(kind, task["key"]):
                log.info("%s 卡片未找到，跳过：%s", label, task.get("title"))
                continue
            if self.stop_event.wait(max(1, min(5, int(self.dwell_getter())))):
                raise TaskStopped()
            self.browser.navigate(page_url, wait_selector=selector, timeout=35)
            result = self.scan_with_wait(kind)
            if not result.get("found"):
                raise RuntimeError(f"{label}回读失败")
            new_current, new_total, incomplete = self._counts(kind, result["tasks"])
            current, total = new_current, max(total, new_total) if kind == "daily" else new_total
            progress(status="running", current=current, total=total, text=f"已确认 {current}/{total} 项")
            if not incomplete:
                break
        if incomplete:
            progress(
                status="warning",
                current=current,
                total=total,
                text=f"仍有 {len(incomplete)} 项需要在 Rewards 页面手动完成",
            )
        else:
            progress(status="done", current=total, total=total, text="今日已全部完成")
