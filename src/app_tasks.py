from __future__ import annotations

import json
import logging
import random
import secrets
import threading
import time
from datetime import datetime
from typing import Any, Callable

import requests

from storage import Storage, today_string

log = logging.getLogger("bing_rewards")
ProgressCallback = Callable[..., None]

TOKEN_URL = "https://login.live.com/oauth20_token.srf"
ACTIVITY_URL = "https://prod.rewardsplatform.microsoft.com/dapi/me/activities"
PROFILE_URL = "https://prod.rewardsplatform.microsoft.com/dapi/me?channel=SAAndroid&options=613"
CLIENT_ID = "0000000040170455"
REDIRECT_URI = "https://login.live.com/oauth20_desktop.srf"
SCOPE = "service::prod.rewardsplatform.microsoft.com::MBI_SSL"
READ_OFFER = "ENUS_readarticle3_30points"
APP_VERSION = "33.9.440810003"
APP_UA = (
    "Mozilla/5.0 (Linux; Android 17; 25113PN0EG Build/CP2A.260605.016; ) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/144.0.7559.132 "
    f"Mobile Safari/537.36 BingSapphire/{APP_VERSION}"
)


class AppTaskService:
    def __init__(self, storage: Storage, browser: Any, stop_event: threading.Event) -> None:
        self.storage = storage
        self.browser = browser
        self.stop_event = stop_event
        self.settings = storage.load_settings()
        self.session = requests.Session()

    @staticmethod
    def parse_activity_response(text: str) -> dict[str, Any] | None:
        try:
            data = json.loads(text)
            response = data.get("response") or {}
            activity = response.get("activity") or {}
            return {
                "points": int(activity.get("p") or 0),
                "duplicate": bool(response.get("isDuplicate")),
                "balance": int(response.get("balance") or 0),
            }
        except (ValueError, TypeError, AttributeError):
            return None

    @staticmethod
    def parse_read_progress(text: str) -> dict[str, int] | None:
        try:
            data = json.loads(text)
            promotions = (data.get("response") or {}).get("promotions") or []
            for promo in promotions:
                attributes = promo.get("attributes") or {}
                if attributes.get("offerid") == READ_OFFER:
                    return {
                        "current": int(attributes.get("progress") or 0),
                        "total": int(attributes.get("max") or 30),
                    }
        except (ValueError, TypeError, AttributeError):
            pass
        return None

    def _headers(self, token: str, extra: dict[str, str] | None = None) -> dict[str, str]:
        headers = {
            "content-type": "application/json; charset=UTF-8",
            "user-agent": APP_UA,
            "x-rewards-appid": f"SAAndroid/{APP_VERSION}",
            "x-rewards-ismobile": "true",
            "x-rewards-country": "cn",
            "x-rewards-language": "zh",
            "authorization": f"Bearer {token}",
        }
        headers.update(extra or {})
        return headers

    def _exchange_token(self, grant_type: str, credential: str) -> str:
        params = {"client_id": CLIENT_ID}
        if grant_type == "authorization_code":
            params.update({"grant_type": grant_type, "code": credential, "redirect_uri": REDIRECT_URI})
        else:
            params.update({"grant_type": "REFRESH_TOKEN", "refresh_token": credential, "scope": SCOPE})
        response = self.session.get(TOKEN_URL, params=params, timeout=20)
        data = response.json()
        if response.status_code >= 400 or data.get("error"):
            raise RuntimeError(str(data.get("error_description") or data.get("error") or f"HTTP {response.status_code}"))
        access = data.get("access_token")
        refresh = data.get("refresh_token")
        if not access or not refresh:
            raise RuntimeError("APP 授权响应缺少令牌")
        self.storage.save_auth({"access_token": access, "refresh_token": refresh, "issued_at": int(time.time())})
        return str(access)

    def ensure_token(self, interactive: bool = False) -> str:
        auth = self.storage.load_auth()
        access = str(auth.get("access_token") or "")
        issued_at = int(auth.get("issued_at") or 0)
        if access and issued_at > 0 and time.time() - issued_at <= 7 * 86400:
            return access
        refresh = str(auth.get("refresh_token") or "")
        if refresh:
            try:
                return self._exchange_token("REFRESH_TOKEN", refresh)
            except Exception as exc:
                log.info("APP 刷新令牌失败，将重新授权：%s", type(exc).__name__)
                if not interactive:
                    from automation import LoginRequired

                    raise LoginRequired("APP 授权已失效，请重新登录账号") from exc
        if not interactive:
            from automation import LoginRequired

            raise LoginRequired("APP 授权未完成，请先点击登录账号")
        code = self.browser.authorize_app(interactive=True)
        return self._exchange_token("authorization_code", code)

    def _authorized_request(
        self, method: str, url: str, payload: dict[str, Any] | None = None, extra_headers: dict[str, str] | None = None
    ) -> requests.Response:
        token = self.ensure_token()
        response = self.session.request(
            method,
            url,
            headers=self._headers(token, extra_headers),
            json=payload,
            timeout=20,
        )
        if response.status_code == 401:
            auth = self.storage.load_auth()
            refresh = str(auth.get("refresh_token") or "")
            if refresh:
                token = self._exchange_token("REFRESH_TOKEN", refresh)
                response = self.session.request(
                    method,
                    url,
                    headers=self._headers(token, extra_headers),
                    json=payload,
                    timeout=20,
                )
        return response

    def _report(self, activity_type: int, offer_id: str | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "amount": 1,
            "id": secrets.token_hex(32),
            "type": activity_type,
            "country": "cn",
            "channel": "SAAndroid",
        }
        if offer_id:
            payload["attributes"] = {"offerid": offer_id}
        extra = {"x-rewards-partnerid": "startapp", "x-rewards-flights": "rwgobig"} if activity_type == 103 else None
        response = self._authorized_request("POST", ACTIVITY_URL, payload, extra)
        if response.status_code < 200 or response.status_code >= 300:
            raise RuntimeError(f"APP 活动上报失败（HTTP {response.status_code}）")
        result = self.parse_activity_response(response.text)
        if result is None:
            raise RuntimeError("APP 活动响应无法解析")
        return result

    def query_read_progress(self) -> dict[str, int]:
        response = self._authorized_request("GET", PROFILE_URL)
        if response.status_code < 200 or response.status_code >= 300:
            raise RuntimeError(f"阅读进度查询失败（HTTP {response.status_code}）")
        progress = self.parse_read_progress(response.text)
        if progress is None:
            raise RuntimeError("未找到 APP 阅读活动进度")
        return progress

    def run_checkin(self, progress: ProgressCallback) -> None:
        app_state = self.storage.load_app_progress()
        cached = app_state.get("checkin", {})
        cached_today = cached.get("date") == today_string()
        cached_points = int(cached.get("points") or 0) if cached_today else 0
        # Always confirm with Microsoft, including same-day re-runs: the local
        # cache only carries today's reported points, never replaces the check.
        progress(
            status="running",
            current=0,
            total=1,
            text="正在向微软核对 APP 签到状态" if cached_today else "正在提交 APP 签到",
        )
        try:
            result = self._report(103)
        except Exception as exc:
            from automation import LoginRequired

            if isinstance(exc, LoginRequired):
                raise
            if not cached_today:
                raise
            log.info("APP 签到重复核对失败，沿用今日本地记录：%s", type(exc).__name__)
            progress(
                status="warning",
                current=1,
                total=1,
                text="今日已签到 · 本次向微软核对失败，稍后可重试",
            )
            return
        points = int(result["points"])
        today_points = points if points > 0 else cached_points
        app_state["checkin"] = {
            "date": today_string(),
            "points": today_points,
            "verified_at": datetime.now().isoformat(timespec="seconds"),
        }
        self.storage.save_app_progress(app_state)
        if points > 0:
            text = f"签到成功 · +{points} 积分"
        elif today_points > 0:
            text = f"今日已签到 · 已向微软核对 · +{today_points} 积分"
        else:
            text = "今日已签到 · 已向微软核对"
        progress(status="done", current=1, total=1, text=text)

    def run_read(self, progress: ProgressCallback) -> None:
        progress(status="running", current=0, total=0, text="正在查询 APP 阅读进度")
        actual = self.query_read_progress()
        current, total = actual["current"], actual["total"]
        app_state = self.storage.load_app_progress()
        report_state = app_state.get("read_reports", {})
        reported = int(report_state.get("count") or 0) if report_state.get("date") == today_string() else 0
        progress(status="running", current=current, total=total, text=f"阅读进度 {current}/{total}")
        if current >= total:
            progress(status="done", current=total, total=total, text="今日阅读已完成")
            return
        while current < total and reported < self.settings["read_daily_limit"]:
            if self.stop_event.is_set():
                from automation import TaskStopped

                raise TaskStopped()
            result = self._report(101, READ_OFFER)
            reported += 1
            if not result["duplicate"]:
                current += 1
            app_state["read_reports"] = {"date": today_string(), "count": reported}
            self.storage.save_app_progress(app_state)
            progress(status="running", current=min(current, total), total=total, text=f"阅读进度 {min(current, total)}/{total}")
            if current < total and reported < self.settings["read_daily_limit"] and self.stop_event.wait(random.uniform(3, 8)):
                from automation import TaskStopped

                raise TaskStopped()
        try:
            verified = self.query_read_progress()
            current, total = verified["current"], verified["total"]
        except Exception as exc:
            log.info("阅读完成回读失败，使用本次进度：%s", type(exc).__name__)
        app_state["read_progress"] = {"date": today_string(), "current": current, "total": total}
        self.storage.save_app_progress(app_state)
        if current >= total:
            progress(status="done", current=total, total=total, text="今日阅读已完成")
        elif reported >= self.settings["read_daily_limit"]:
            progress(status="warning", current=current, total=total, text=f"已达今日上报上限 · 服务端进度 {current}/{total}")
        else:
            progress(status="warning", current=current, total=total, text=f"阅读尚未完成 · 服务端进度 {current}/{total}")
