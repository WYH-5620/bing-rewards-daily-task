from __future__ import annotations

import copy
import json
import logging
import os
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

APP_NAME = "微软必应奖励每日任务程序"
APP_VERSION = "2.3.2"
STAGE_ORDER = ["daily_activities", "daily_tasks", "app_checkin", "app_read", "search"]
STAGE_LABELS = {
    "daily_activities": "每日活动",
    "daily_tasks": "日常任务",
    "app_checkin": "APP 签到",
    "app_read": "APP 阅读",
    "search": "必应搜索",
}
DEFAULT_SETTINGS: dict[str, Any] = {
    "search_count": 20,
    "search_delay_min": 8,
    "search_delay_max": 15,
    "search_form": "QBLH",
    "search_word_source": "hot",
    "custom_search_words": "",
    "read_daily_limit": 10,
    "task_dwell_seconds": 2,
    "theme": "system",
}


def today_string() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def new_stages() -> dict[str, dict[str, Any]]:
    return {
        key: {
            "label": STAGE_LABELS[key],
            "status": "pending",
            "current": 0,
            "total": 0,
            "text": "等待执行",
        }
        for key in STAGE_ORDER
    }


def new_state() -> dict[str, Any]:
    return {
        "date": today_string(),
        "running": False,
        "mode": "",
        "overall": "idle",
        "headline": "准备就绪",
        "detail": "请先登录账号，再检测连通性",
        "current_stage": "",
        "login_required": False,
        "stages": new_stages(),
        "started_at": "",
        "finished_at": "",
        "last_error": "",
    }


class Storage:
    """JSON settings/state plus DPAPI-protected APP credentials."""

    def __init__(self, data_dir: str | Path | None = None, settings_path: str | Path | None = None) -> None:
        override = data_dir or os.environ.get("BING_REWARDS_DATA_DIR")
        if override:
            self.root = Path(override).expanduser().resolve()
        else:
            local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
            self.root = Path(local) / APP_NAME
        self.browser_dir = self.root / "browser"
        self.log_dir = self.root / "logs"
        self.root.mkdir(parents=True, exist_ok=True)
        self.browser_dir.mkdir(parents=True, exist_ok=True)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.settings_path = Path(settings_path).resolve() if settings_path else self.root / "settings.json"
        self.state_path = self.root / "state.json"
        self.account_status_path = self.root / "account_status.json"
        self.control_path = self.root / "control.json"
        self.app_progress_path = self.root / "app_progress.json"
        self.auth_path = self.root / "auth.bin"
        self._configure_logging()

    def _configure_logging(self) -> None:
        logger = logging.getLogger("bing_rewards")
        if logger.handlers:
            return
        logger.setLevel(logging.INFO)
        handler = logging.FileHandler(
            self.log_dir / f"app-{datetime.now():%Y%m%d}.log", encoding="utf-8"
        )
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logger.addHandler(handler)

    @staticmethod
    def _read_json(path: Path, default: Any) -> Any:
        try:
            with path.open("r", encoding="utf-8") as handle:
                return json.load(handle)
        except (OSError, ValueError, TypeError):
            return copy.deepcopy(default)

    @staticmethod
    def _write_json(path: Path, value: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(value, ensure_ascii=False, indent=2)
        temp_name = ""
        try:
            with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", dir=path.parent, prefix=path.name + ".", delete=False
            ) as handle:
                handle.write(payload)
                temp_name = handle.name
            os.replace(temp_name, path)
        finally:
            if temp_name and os.path.exists(temp_name):
                try:
                    os.unlink(temp_name)
                except OSError:
                    pass

    def load_settings(self) -> dict[str, Any]:
        raw = self._read_json(self.settings_path, {})
        return self.validate_settings({**DEFAULT_SETTINGS, **raw})

    @staticmethod
    def validate_settings(raw: dict[str, Any]) -> dict[str, Any]:
        def integer(name: str, minimum: int, maximum: int) -> int:
            try:
                value = int(raw.get(name, DEFAULT_SETTINGS[name]))
            except (TypeError, ValueError):
                value = DEFAULT_SETTINGS[name]
            return max(minimum, min(maximum, value))

        settings = copy.deepcopy(DEFAULT_SETTINGS)
        settings["search_count"] = integer("search_count", 1, 50)
        settings["search_delay_min"] = integer("search_delay_min", 3, 120)
        settings["search_delay_max"] = integer("search_delay_max", 3, 180)
        if settings["search_delay_max"] < settings["search_delay_min"]:
            settings["search_delay_max"] = settings["search_delay_min"]
        settings["read_daily_limit"] = integer("read_daily_limit", 1, 30)
        settings["task_dwell_seconds"] = integer("task_dwell_seconds", 1, 5)
        form = str(raw.get("search_form", "QBLH")).strip()
        settings["search_form"] = form[:30] or "QBLH"
        source = str(raw.get("search_word_source", "hot"))
        settings["search_word_source"] = source if source in {"hot", "english", "custom"} else "hot"
        settings["custom_search_words"] = str(raw.get("custom_search_words", ""))[:12000]
        theme = str(raw.get("theme", "system"))
        settings["theme"] = theme if theme in {"system", "light", "dark"} else "system"
        return settings

    def save_settings(self, settings: dict[str, Any]) -> dict[str, Any]:
        validated = self.validate_settings(settings)
        self._write_json(self.settings_path, validated)
        return validated

    def load_state(self, observer: bool = False) -> dict[str, Any]:
        state = self._read_json(self.state_path, new_state())
        if not isinstance(state, dict) or state.get("date") != today_string():
            return new_state()
        base = new_state()
        base.update(state)
        stages = new_stages()
        for key in STAGE_ORDER:
            saved = state.get("stages", {}).get(key, {})
            if isinstance(saved, dict):
                stages[key].update(saved)
                if not observer and stages[key]["status"] == "running":
                    stages[key]["status"] = "pending"
                    stages[key]["text"] = "等待重新核对"
        base["stages"] = stages
        if not observer:
            base["running"] = False
            base["mode"] = ""
            if base.get("overall") in {"running", "detecting", "logging_in"}:
                base["overall"] = "idle"
                base["headline"] = "准备就绪"
                base["detail"] = "请先登录账号，再检测连通性"
            base["login_required"] = False
        return base

    def save_state(self, state: dict[str, Any]) -> None:
        self._write_json(self.state_path, state)

    def load_account_status(self) -> dict[str, Any]:
        value = self._read_json(self.account_status_path, {})
        if not isinstance(value, dict) or not value:
            return {}
        if "logged_in" not in value and "detected" not in value:
            # 2.2.x persisted only "connected". Treat an old connected account as
            # logged in, but require one fresh connectivity check before signing.
            value["logged_in"] = bool(value.get("connected"))
            value["detected"] = False
            value["connected"] = False
            if value["logged_in"] and not value.get("error"):
                value["checked_at"] = ""
        value.setdefault("logged_in", False)
        value.setdefault("detected", False)
        value.setdefault("connected", False)
        return value

    def load_app_progress(self) -> dict[str, Any]:
        value = self._read_json(self.app_progress_path, {})
        return value if isinstance(value, dict) else {}

    def save_app_progress(self, value: dict[str, Any]) -> None:
        self._write_json(self.app_progress_path, value)

    def save_account_status(self, value: dict[str, Any]) -> None:
        self._write_json(self.account_status_path, value)

    def save_auth(self, value: dict[str, Any]) -> None:
        import win32crypt

        payload = json.dumps(value, ensure_ascii=False).encode("utf-8")
        encrypted = win32crypt.CryptProtectData(payload, APP_NAME, None, None, None, 0)
        temp = self.auth_path.with_suffix(".tmp")
        temp.write_bytes(encrypted)
        os.replace(temp, self.auth_path)

    def load_auth(self) -> dict[str, Any]:
        if not self.auth_path.exists():
            return {}
        try:
            import win32crypt

            _, payload = win32crypt.CryptUnprotectData(self.auth_path.read_bytes(), None, None, None, 0)
            value = json.loads(payload.decode("utf-8"))
            return value if isinstance(value, dict) else {}
        except Exception:
            return {}

    def clear_auth(self) -> None:
        try:
            self.auth_path.unlink(missing_ok=True)
        except OSError:
            pass

    def open_folder(self) -> None:
        os.startfile(str(self.root))  # type: ignore[attr-defined]
