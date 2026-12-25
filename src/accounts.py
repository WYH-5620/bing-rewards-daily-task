from __future__ import annotations

# 多账号实现暂时停用，完整保留供后续恢复；当前 main.py 不再导入本模块。
# 以下原实现整体置于停用注释块，不执行。
"""

import copy
import json
import logging
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any

from storage import APP_NAME, APP_VERSION, Storage

log = logging.getLogger("bing_rewards")


class AccountManager:
    def __init__(self, root: str | Path | None = None) -> None:
        self.root_storage = Storage(root)
        self.root = self.root_storage.root
        self.accounts_path = self.root / "accounts.json"
        self.processes: dict[str, subprocess.Popen] = {}
        self._data = self._load()

    def _load(self) -> dict[str, Any]:
        data = self.root_storage._read_json(self.accounts_path, {})
        if not isinstance(data, dict) or not isinstance(data.get("accounts"), list) or not data["accounts"]:
            data = {
                "accounts": [{"id": "default", "name": "主账号", "enabled": True, "legacy": True}],
                "selected": "default",
            }
            self.root_storage._write_json(self.accounts_path, data)
        data.setdefault("selected", data["accounts"][0]["id"])
        if data["selected"] not in {item.get("id") for item in data["accounts"]}:
            data["selected"] = data["accounts"][0]["id"]
        return data

    def _save(self) -> None:
        self.root_storage._write_json(self.accounts_path, self._data)

    def storage_for(self, account_id: str) -> Storage:
        account = self.account(account_id)
        root = self.root if account.get("legacy") else self.root / "accounts" / account_id
        return Storage(root, settings_path=self.root / "settings.json")

    def account(self, account_id: str) -> dict[str, Any]:
        for account in self._data["accounts"]:
            if account.get("id") == account_id:
                return account
        raise KeyError("账号不存在")

    def select(self, account_id: str) -> None:
        self.account(account_id)
        self._data["selected"] = account_id
        self._save()

    def add_account(self, name: str) -> str:
        name = self._valid_name(name)
        account_id = "acct_" + uuid.uuid4().hex[:10]
        self._data["accounts"].append({"id": account_id, "name": name, "enabled": True, "legacy": False})
        self._data["selected"] = account_id
        self._save()
        self.storage_for(account_id)  # Creates only this app's account-specific directory.
        self._launch(account_id, "detect")
        return account_id

    def rename_account(self, account_id: str, name: str) -> None:
        self.account(account_id)["name"] = self._valid_name(name)
        self._save()

    @staticmethod
    def _valid_name(name: str) -> str:
        value = str(name or "").strip()
        if not value:
            raise ValueError("请输入账号名称")
        if len(value) > 24:
            raise ValueError("账号名称不能超过 24 个字符")
        return value

    def set_enabled(self, account_id: str, enabled: bool) -> None:
        self.account(account_id)["enabled"] = bool(enabled)
        self._save()
        if not enabled:
            self.stop(account_id)

    def remove_account(self, account_id: str) -> None:
        account = self.account(account_id)
        if account.get("legacy"):
            raise ValueError("主账号不能移除，可选择停用")
        self.stop(account_id)
        self._data["accounts"] = [item for item in self._data["accounts"] if item.get("id") != account_id]
        if self._data["selected"] == account_id:
            self._data["selected"] = self._data["accounts"][0]["id"]
        self._save()
        # Removal is intentionally list-only. Browser credentials are left in the
        # account-specific folder for the user to inspect or delete manually.

    def _reap(self, account_id: str) -> None:
        process = self.processes.get(account_id)
        if not process or process.poll() is None:
            return
        self.processes.pop(account_id, None)
        storage = self.storage_for(account_id)
        state = storage.load_state(observer=True)
        if state.get("running"):
            state["running"] = False
            state["login_required"] = False
            state["overall"] = "attention"
            state["headline"] = "任务已中断"
            state["detail"] = "工作进程已退出，请重新核对"
            storage.save_state(state)

    def _launch(self, account_id: str, action: str) -> bool:
        self._reap(account_id)
        if account_id in self.processes:
            return False
        if getattr(sys, "frozen", False):
            command = [sys.executable, "--worker", account_id, "--action", action]
        else:
            command = [sys.executable, str(Path(__file__).resolve().parent / "main.py"), "--worker", account_id, "--action", action]
        env = os.environ.copy()
        env["BING_REWARDS_DATA_DIR"] = str(self.root)
        env["BING_REWARDS_ALLOW_MULTIPLE"] = "1"
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        process = subprocess.Popen(
            command,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
        )
        self.processes[account_id] = process
        return True

    def start(self, account_id: str | None = None) -> list[str]:
        if account_id:
            candidates = [self.account(account_id)]
        else:
            candidates = [item for item in self._data["accounts"] if item.get("enabled")]
        started = []
        for account in candidates:
            if self._launch(account["id"], "run"):
                started.append(account["id"])
        return started

    def detect(self, account_id: str | None = None) -> list[str]:
        candidates = [self.account(account_id)] if account_id else self._data["accounts"]
        started = []
        for account in candidates:
            if self._launch(account["id"], "detect"):
                started.append(account["id"])
        return started

    def stop(self, account_id: str | None = None) -> None:
        candidates = [self.account(account_id)] if account_id else self._data["accounts"]
        for account in candidates:
            storage = self.storage_for(account["id"])
            storage._write_json(storage.control_path, {"command": "stop", "ts": time.time()})

    def get_state(self) -> dict[str, Any]:
        accounts = []
        for record in self._data["accounts"]:
            account_id = record["id"]
            self._reap(account_id)
            storage = self.storage_for(account_id)
            item = copy.deepcopy(record)
            item["state"] = storage.load_state(observer=True)
            item["connectivity"] = storage.load_account_status()
            accounts.append(item)
        selected = self._data["selected"]
        settings = self.root_storage.load_settings()
        return {
            "accounts": accounts,
            "selected": selected,
            "settings": settings,
            "version": APP_VERSION,
            "data_dir": str(self.root),
            "any_running": any(item["state"].get("running") for item in accounts),
            "enabled_count": sum(1 for item in accounts if item.get("enabled")),
        }

    def shutdown(self) -> None:
        self.stop()

    def open_folder(self) -> None:
        os.startfile(str(self.root))  # type: ignore[attr-defined]
"""
