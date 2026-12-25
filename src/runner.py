from __future__ import annotations

import copy
import logging
import random
import threading
import time
import uuid
from datetime import datetime
from typing import Any, Callable
from urllib.parse import urlencode

from app_tasks import AppTaskService
from automation import BrowserManager, LoginRequired, RewardsTasks, TaskStopped
from keywords import get_search_words
from rewards_status import RewardsStatusError
from storage import APP_VERSION, STAGE_LABELS, STAGE_ORDER, Storage, new_state, today_string

log = logging.getLogger("bing_rewards")


class TaskRunner:
    def __init__(self, storage: Storage) -> None:
        self.storage = storage
        self.stop_event = threading.Event()
        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self._state = storage.load_state()
        self._mode = "tasks"
        self.browser = BrowserManager(self.stop_event, self._set_login_required)
        self.rewards = RewardsTasks(
            self.browser,
            self.stop_event,
            dwell_getter=lambda: self.storage.load_settings()["task_dwell_seconds"],
        )

    def get_state(self) -> dict[str, Any]:
        with self._lock:
            state = copy.deepcopy(self._state)
        status = self.storage.load_account_status()
        running = self.is_running()
        logged_in = bool(status.get("logged_in"))
        detected = bool(status.get("detected")) and bool(status.get("connected"))
        state["settings"] = self.storage.load_settings()
        state["connectivity"] = status
        state["can_login"] = not running and not logged_in
        state["can_detect"] = not running and logged_in
        state["can_start"] = not running and logged_in and detected
        state["version"] = APP_VERSION
        state["data_dir"] = str(self.storage.root)
        return state

    def _logged_in(self) -> bool:
        return bool(self.storage.load_account_status().get("logged_in"))

    def _ready_to_start(self) -> bool:
        status = self.storage.load_account_status()
        return bool(status.get("logged_in") and status.get("detected") and status.get("connected"))

    def is_running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def wait(self, timeout: float | None = None) -> None:
        if self._thread:
            self._thread.join(timeout)

    def _save_locked(self) -> None:
        try:
            self.storage.save_state(self._state)
        except OSError:
            log.exception("保存运行状态失败")

    def _set_login_required(self, required: bool) -> None:
        with self._lock:
            self._state["login_required"] = required
            if required:
                if self._mode == "login":
                    self._state["headline"] = "需要微软账号登录"
                    self._state["detail"] = "请在打开的窗口中完成登录"
                else:
                    self._state["headline"] = "需要重新登录"
                    self._state["detail"] = "登录状态已失效，请点击登录账号并重新检测连通性"
            elif self._state["running"]:
                mode_headlines = {"tasks": "正在签到", "detect": "正在检测账号", "login": "正在登录账号"}
                self._state["headline"] = mode_headlines.get(self._mode, "正在处理")
                stage = self._state.get("current_stage")
                self._state["detail"] = self._state["stages"].get(stage, {}).get("text", "后台任务继续执行")
            self._save_locked()

    def _update_stage(self, stage: str, **changes: Any) -> None:
        with self._lock:
            self._state["current_stage"] = stage
            self._state["stages"][stage].update(changes)
            if changes.get("status") == "running":
                self._state["headline"] = "正在签到"
                self._state["detail"] = changes.get("text", STAGE_LABELS[stage])
            self._save_locked()

    def _apply_snapshot(
        self,
        snapshot: dict[str, Any],
        during_search: bool = False,
        update_stage: bool = True,
        mark_detected: bool = False,
    ) -> None:
        with self._lock:
            connectivity = self.storage.load_account_status()
            already_detected = bool(connectivity.get("detected")) and bool(connectivity.get("connected"))
            fields = {
                "logged_in": True,
                "balance": snapshot.get("balance", 0),
                "today_points": snapshot.get("today_points", 0),
                "search": snapshot.get("search"),
            }
            if mark_detected:
                fields.update(
                    {
                        "detected": True,
                        "connected": True,
                        "checked_at": datetime.now().isoformat(timespec="seconds"),
                        "error": "",
                    }
                )
            else:
                # Task snapshots refresh balance/search but do not count as the
                # explicit connectivity check required before signing.
                fields.update({"detected": already_detected, "connected": already_detected})
            connectivity.update(fields)
            self.storage.save_account_status(connectivity)
            search = snapshot.get("search")
            if search and update_stage:
                stage = self._state["stages"]["search"]
                progress, maximum = int(search.get("progress") or 0), int(search.get("max") or 0)
                if int(search.get("per_search") or 0) > 0 or search.get("complete"):
                    current, total = int(search.get("current") or 0), int(search.get("total") or 0)
                    stage["current"] = current
                    stage["total"] = total
                    if search.get("complete"):
                        stage["status"] = "done"
                        stage["text"] = f"服务端确认 {current}/{total} 次 · {progress}/{maximum} 积分"
                    else:
                        if during_search:
                            stage["status"] = "running"
                        elif stage.get("status") == "done":
                            stage["status"] = "pending"
                        stage["text"] = f"服务端确认 {current}/{total} 次 · {progress}/{maximum} 积分"
                else:
                    stage["text"] = f"服务端搜索积分 {progress}/{maximum}"
            self._save_locked()

    def _record_login_success(self, snapshot: dict[str, Any]) -> None:
        self.storage.save_account_status(
            {
                "logged_in": True,
                "detected": False,
                "connected": False,
                "balance": snapshot.get("balance", 0),
                "today_points": snapshot.get("today_points", 0),
                "search": snapshot.get("search"),
                "checked_at": "",
                "error": "",
            }
        )

    def _record_connectivity_error(self, exc: Exception, logged_out: bool | None = None) -> None:
        connectivity = self.storage.load_account_status()
        if logged_out is None:
            logged_out = isinstance(exc, RewardsStatusError) and exc.reason == "nosession"
        if logged_out:
            connectivity["logged_in"] = False
        else:
            connectivity["logged_in"] = bool(connectivity.get("logged_in"))
        connectivity.update(
            {
                "detected": False,
                "connected": False,
                "balance": None,
                "today_points": 0,
                "search": None,
                "checked_at": datetime.now().isoformat(timespec="seconds"),
                "error": self._friendly_error(exc),
            }
        )
        self.storage.save_account_status(connectivity)

    def start(self) -> bool:
        with self._lock:
            if self.is_running() or not self._ready_to_start():
                return False
            self.stop_event.clear()
            self._mode = "tasks"
            if self._state.get("date") != today_string():
                self._state = new_state()
            # Keep today's counts. The search stage will replace local counts with
            # the server snapshot instead of starting from zero on every recheck.
            for stage in self._state["stages"].values():
                if stage.get("status") == "running":
                    stage["status"] = "pending"
            self._state.update(
                {
                    "running": True,
                    "mode": "tasks",
                    "overall": "running",
                    "headline": "正在签到",
                    "detail": "正在准备后台任务",
                    "started_at": datetime.now().isoformat(timespec="seconds"),
                    "finished_at": "",
                    "last_error": "",
                    "login_required": False,
                }
            )
            self._save_locked()
            self._thread = threading.Thread(target=self._run, name="rewards-worker", daemon=True)
            self._thread.start()
            return True

    def detect(self) -> bool:
        with self._lock:
            if self.is_running() or not self._logged_in():
                return False
            self.stop_event.clear()
            self._mode = "detect"
            self._state.update(
                {
                    "running": True,
                    "mode": "detect",
                    "overall": "detecting",
                    "headline": "正在检测账号",
                    "detail": "只读取登录状态、积分余额与搜索进度",
                    "current_stage": "",
                    "login_required": False,
                }
            )
            self._save_locked()
            self._thread = threading.Thread(target=self._run_detect, name="rewards-detect", daemon=True)
            self._thread.start()
            return True

    def login(self) -> bool:
        with self._lock:
            if self.is_running() or self._logged_in():
                return False
            self.stop_event.clear()
            self._mode = "login"
            self._state.update(
                {
                    "running": True,
                    "mode": "login",
                    "overall": "logging_in",
                    "headline": "请登录微软账号",
                    "detail": "在弹出的微软窗口中完成登录",
                    "current_stage": "",
                    "login_required": True,
                    "last_error": "",
                }
            )
            self._save_locked()
            self._thread = threading.Thread(target=self._run_login, name="rewards-login", daemon=True)
            self._thread.start()
            return True

    def stop(self) -> None:
        self.stop_event.set()
        with self._lock:
            if self._state["running"]:
                self._state["headline"] = "正在停止"
                self._state["detail"] = "等待当前网络请求结束"
                self._save_locked()

    def shutdown(self) -> None:
        self.stop()
        self.browser.shutdown()

    def _run_detect(self) -> None:
        try:
            snapshot = self.browser.get_rewards_snapshot(interactive=False)
            self._apply_snapshot(snapshot, update_stage=False, mark_detected=True)
            with self._lock:
                search = snapshot.get("search") or {}
                self._state["overall"] = "connected"
                self._state["headline"] = "账号连接正常"
                detail = f"积分余额 {snapshot.get('balance', 0):,}"
                if search:
                    detail += f" · 搜索 {search.get('progress', 0)}/{search.get('max', 0)} 积分"
                self._state["detail"] = detail
                self._state["last_error"] = ""
        except TaskStopped:
            with self._lock:
                self._state["overall"] = "stopped"
                self._state["headline"] = "已停止检测"
                self._state["detail"] = "可点击检测连通性重新检查"
        except RewardsStatusError as exc:
            log.info("账号连通检测失败：%s", exc.reason)
            self._record_connectivity_error(exc)
            with self._lock:
                self._state["overall"] = "attention"
                if exc.reason == "nosession":
                    self._state["headline"] = "尚未登录"
                    self._state["detail"] = "请先点击登录账号完成微软登录"
                else:
                    self._state["headline"] = "账号连接失败"
                    self._state["detail"] = self._friendly_error(exc)
                self._state["last_error"] = self._friendly_error(exc)
        except Exception as exc:
            log.info("账号连通检测失败：%s", type(exc).__name__)
            self._record_connectivity_error(exc)
            with self._lock:
                self._state["overall"] = "attention"
                self._state["headline"] = "账号连接失败"
                self._state["detail"] = self._friendly_error(exc)
                self._state["last_error"] = self._friendly_error(exc)
        finally:
            self.browser.shutdown()
            with self._lock:
                self._state["running"] = False
                self._state["mode"] = ""
                self._state["login_required"] = False
                self._state["finished_at"] = datetime.now().isoformat(timespec="seconds")
                self._save_locked()

    def _run_login(self) -> None:
        try:
            snapshot = self.browser.get_rewards_snapshot(interactive=True)
            self._record_login_success(snapshot)
            detail = "请点击“检测连通性”，通过后即可一键签到"
            try:
                self._app_service().ensure_token(interactive=True)
            except TaskStopped:
                raise
            except Exception as exc:
                log.info("登录阶段 APP 授权未完成：%s", type(exc).__name__)
                detail = "请点击“检测连通性”；APP 授权未完成，若 APP 任务提示授权失效请重新登录账号"
            with self._lock:
                self._state["overall"] = "idle"
                self._state["headline"] = "已登录"
                self._state["detail"] = detail
                self._state["last_error"] = ""
        except TaskStopped:
            with self._lock:
                self._state["overall"] = "stopped"
                self._state["headline"] = "已取消登录"
                self._state["detail"] = "需要时可再次点击登录账号"
        except Exception as exc:
            log.info("账号登录未完成：%s", type(exc).__name__)
            error = "登录窗口已关闭，请重新点击登录账号" if isinstance(exc, LoginRequired) else self._friendly_error(exc)
            self._record_connectivity_error(RuntimeError(error), logged_out=True)
            with self._lock:
                self._state["overall"] = "attention"
                self._state["headline"] = "登录未完成"
                self._state["detail"] = error
                self._state["last_error"] = error
        finally:
            self.browser.shutdown()
            with self._lock:
                self._state["running"] = False
                self._state["mode"] = ""
                self._state["login_required"] = False
                self._state["finished_at"] = datetime.now().isoformat(timespec="seconds")
                self._save_locked()

    def _run(self) -> None:
        stopped = False
        login_expired = False
        login_error = ""
        try:
            steps: dict[str, Callable[[], None]] = {
                "daily_activities": lambda: self.rewards.run(
                    "daily", lambda **kw: self._update_stage("daily_activities", **kw)
                ),
                "daily_tasks": lambda: self.rewards.run(
                    "earn", lambda **kw: self._update_stage("daily_tasks", **kw)
                ),
                "app_checkin": lambda: self._app_service().run_checkin(
                    lambda **kw: self._update_stage("app_checkin", **kw)
                ),
                "app_read": lambda: self._app_service().run_read(
                    lambda **kw: self._update_stage("app_read", **kw)
                ),
                "search": self._run_search,
            }
            for stage in STAGE_ORDER:
                if self.stop_event.is_set():
                    stopped = True
                    break
                try:
                    steps[stage]()
                except TaskStopped:
                    stopped = True
                    break
                except LoginRequired as exc:
                    login_expired = True
                    login_error = self._friendly_error(exc)
                    if "登录" not in login_error and "授权" not in login_error:
                        login_error = "登录状态已失效，请重新登录账号并检测连通性"
                    changes: dict[str, Any] = {"status": "error", "text": login_error}
                    if stage in {"daily_activities", "daily_tasks"}:
                        changes.update({"current": 0, "total": 0})
                    self._update_stage(stage, **changes)
                    self._record_connectivity_error(RuntimeError(login_error), logged_out=True)
                    with self._lock:
                        self._state["last_error"] = f"{STAGE_LABELS[stage]}：{login_error}"
                        self._save_locked()
                    break
                except Exception as exc:
                    log.exception("阶段执行失败：%s", stage)
                    changes: dict[str, Any] = {"status": "error", "text": self._friendly_error(exc)}
                    if stage in {"daily_activities", "daily_tasks"}:
                        changes.update({"current": 0, "total": 0})
                    self._update_stage(stage, **changes)
                    with self._lock:
                        self._state["last_error"] = f"{STAGE_LABELS[stage]}：{self._friendly_error(exc)}"
                        self._save_locked()
        finally:
            self.browser.shutdown()
            with self._lock:
                self._state["running"] = False
                self._state["mode"] = ""
                self._state["login_required"] = False
                self._state["finished_at"] = datetime.now().isoformat(timespec="seconds")
                statuses = [self._state["stages"][key]["status"] for key in STAGE_ORDER]
                if login_expired:
                    self._state["overall"] = "attention"
                    self._state["headline"] = "需要重新登录"
                    self._state["detail"] = "请点击登录账号，完成后再点击检测连通性"
                    self._state["last_error"] = login_error
                elif stopped or self.stop_event.is_set():
                    self._state["overall"] = "stopped"
                    self._state["headline"] = "已停止"
                    self._state["detail"] = "下次开始会重新核对各项完成状态"
                    for key in STAGE_ORDER:
                        if self._state["stages"][key]["status"] == "running":
                            self._state["stages"][key].update({"status": "pending", "text": "已停止"})
                elif any(status in {"warning", "error"} for status in statuses):
                    self._state["overall"] = "attention"
                    self._state["headline"] = "本轮已结束"
                    self._state["detail"] = "部分项目需要留意，具体原因见对应任务"
                else:
                    self._state["overall"] = "done"
                    self._state["headline"] = "今日签到完成"
                    self._state["detail"] = "各项任务均已确认完成"
                self._save_locked()

    @staticmethod
    def _friendly_error(exc: Exception) -> str:
        if isinstance(exc, TimeoutError):
            return "页面加载超时，请检查网络后重试"
        text = str(exc).strip()
        if not text:
            return "执行失败，请稍后重试"
        return text[:160]

    def _app_service(self) -> AppTaskService:
        return AppTaskService(self.storage, self.browser, self.stop_event)

    def _task_snapshot(self) -> dict[str, Any]:
        """Read account state without ever opening a login window during signing."""
        try:
            return self.browser.get_rewards_snapshot(interactive=False)
        except RewardsStatusError as exc:
            if exc.reason == "nosession":
                raise LoginRequired("登录状态已失效，请重新登录账号并检测连通性") from exc
            raise

    def _wait_before_search(self, seconds: int, completed: int, total: int) -> None:
        deadline = time.monotonic() + seconds
        while True:
            remaining = max(0, round(deadline - time.monotonic()))
            if remaining <= 0:
                return
            self._update_stage(
                "search",
                status="running",
                current=completed,
                total=total,
                text=f"下一次搜索倒计时 {remaining} 秒",
            )
            if self.stop_event.wait(min(1, remaining)):
                raise TaskStopped()

    def _run_search(self) -> None:
        stage = "search"
        settings = self.storage.load_settings()
        self._update_stage(stage, status="running", text="正在读取微软搜索积分进度")
        server_search: dict[str, Any] | None = None
        try:
            snapshot = self._task_snapshot()
            server_search = snapshot.get("search")
            self._apply_snapshot(snapshot, during_search=True)
        except RewardsStatusError as exc:
            log.info("搜索服务端进度不可用，使用本地进度：%s", exc.reason)
        except AttributeError:
            # Keeps lightweight test doubles and future alternate browser backends compatible.
            log.info("当前浏览器后端不支持账号状态接口，使用本地进度")

        stage_state = self._state["stages"][stage]
        if server_search and int(server_search.get("per_search") or 0) <= 0 and server_search.get("complete"):
            total = int(stage_state.get("total") or settings["search_count"])
            self._update_stage(
                stage,
                status="done",
                current=total,
                total=total,
                text=f"服务端搜索积分 {server_search.get('progress')}/{server_search.get('max')} · 已完成",
            )
            return
        if server_search and int(server_search.get("per_search") or 0) <= 0 and not server_search.get("complete"):
            log.info("搜索接口未返回单次积分，使用本地进度")
            server_search = None
        if server_search:
            total = int(server_search.get("total") or settings["search_count"])
            completed = int(server_search.get("current") or 0)
            remaining = server_search.get("remaining")
            if remaining is None:
                remaining = max(0, total - completed)
            if server_search.get("complete") or remaining <= 0:
                self._update_stage(
                    stage,
                    status="done",
                    current=completed,
                    total=total,
                    text=f"服务端确认 {completed}/{total} 次 · {server_search.get('progress')}/{server_search.get('max')} 积分",
                )
                return
        else:
            total = int(stage_state.get("total") or settings["search_count"])
            completed = min(total, int(stage_state.get("current") or 0))
            remaining = max(0, total - completed)
            if remaining <= 0:
                self._update_stage(stage, status="done", current=completed, total=total, text="沿用今日已完成记录")
                return
            self._update_stage(
                stage,
                status="running",
                current=completed,
                total=total,
                text=f"服务端不可用，按本地记录继续剩余 {remaining} 次",
            )

        needed = max(1, int(remaining))
        words = get_search_words(settings["search_word_source"], settings["custom_search_words"], max(6, needed * 2 + 3))
        max_attempts = min(60, max(6, needed * 2 + 4))
        stalled = 0
        nav_failures = 0
        last_points = int(server_search.get("progress") or 0) if server_search else 0
        for attempt in range(max_attempts):
            if self.stop_event.is_set():
                raise TaskStopped()
            if attempt > 0:
                self._wait_before_search(
                    random.randint(settings["search_delay_min"], settings["search_delay_max"]), completed, total
                )
            word = words[attempt % len(words)]
            self._update_stage(stage, status="running", current=completed, total=total, text=f"正在搜索：{word}")
            params = {
                "q": word,
                "form": settings["search_form"],
                "sp": "-1",
                "lq": "0",
                "pq": word,
                "qs": "n",
                "cvid": uuid.uuid4().hex,
            }
            url = "https://cn.bing.com/search?" + urlencode(params)
            try:
                landed = self.browser.navigate(url, timeout=32)
                if "bing.com" not in landed or is_login_page(landed):
                    raise RuntimeError("搜索页面未正确打开")
                self.browser.evaluate(
                    "window.scrollTo({top: Math.floor(Math.random() * Math.max(1, document.body.scrollHeight - innerHeight)), behavior: 'auto'}); true"
                )
                nav_failures = 0
            except TaskStopped:
                raise
            except Exception as exc:
                nav_failures += 1
                log.info("搜索页打开失败（连续 %s 次）：%s", nav_failures, type(exc).__name__)
                if nav_failures >= 3:
                    raise RuntimeError("连续 3 次搜索失败，请检查网络或登录状态") from exc
                if self.stop_event.wait(2):
                    raise TaskStopped()
                continue
            if self.stop_event.wait(1.2):
                raise TaskStopped()

            if server_search:
                snapshot = self._task_snapshot()
                latest = snapshot.get("search")
                if not latest:
                    raise RewardsStatusError("format", "未读取到搜索活动进度")
                server_search = latest
                self._apply_snapshot(snapshot, during_search=True)
                points = int(latest.get("progress") or 0)
                total = int(latest.get("total") or total)
                completed = int(latest.get("current") or completed)
                if latest.get("complete"):
                    self._update_stage(
                        stage,
                        status="done",
                        current=completed,
                        total=total,
                        text=f"服务端确认 {completed}/{total} 次 · {points}/{latest.get('max')} 积分",
                    )
                    return
                if points > last_points:
                    stalled = 0
                    last_points = points
                    self._update_stage(
                        stage,
                        status="running",
                        current=completed,
                        total=total,
                        text=f"已计入 {completed}/{total} 次 · {points}/{latest.get('max')} 积分",
                    )
                else:
                    stalled += 1
                    self._update_stage(
                        stage,
                        status="running",
                        current=completed,
                        total=total,
                        text=f"本次尚未计入，微软仍为 {points}/{latest.get('max')} 积分",
                    )
                    if stalled >= 3:
                        self._update_stage(stage, status="running", current=completed, total=total, text="积分可能延迟，等待后重新核对")
                        if self.stop_event.wait(15):
                            raise TaskStopped()
                        stalled = 0
            else:
                completed = min(total, completed + 1)
                self._update_stage(
                    stage,
                    status="running",
                    current=completed,
                    total=total,
                    text=f"已打开 {completed}/{total} 次搜索页（本地计数）",
                )
                if completed >= total:
                    self._update_stage(stage, status="done", current=completed, total=total, text=f"已完成 {total} 次搜索")
                    return

        if server_search:
            remaining_points = max(0, int(server_search.get("max") or 0) - int(server_search.get("progress") or 0))
            self._update_stage(
                stage,
                status="warning",
                current=completed,
                total=total,
                text=f"已达本轮补跑上限，微软仍差 {remaining_points} 积分",
            )
        else:
            self._update_stage(stage, status="warning", current=completed, total=total, text=f"已确认 {completed}/{total} 次搜索")


def is_login_page(url: str) -> bool:
    lowered = (url or "").lower()
    return "login.live.com" in lowered or "login.microsoftonline.com" in lowered
