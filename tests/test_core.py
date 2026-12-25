from __future__ import annotations

import json
import shutil
import sys
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from unittest.mock import patch

# from accounts import AccountManager  # 多账号实现整体停用，保留供后续恢复
from app_tasks import AppTaskService
from automation import LoginRequired, RewardsTasks
from keywords import parse_custom_words, parse_trends_titles
from rewards_status import parse_rewards_snapshot
from runner import TaskRunner
from storage import DEFAULT_SETTINGS, STAGE_ORDER, Storage, new_state, today_string

TEMP = ROOT / "tests" / "_temp" / "unit"


def mark_ready(storage: Storage) -> None:
    storage.save_account_status({
        "logged_in": True,
        "detected": True,
        "connected": True,
        "balance": 8553,
        "today_points": 57,
        "search": None,
        "checked_at": "2026-12-26T02:30:00",
        "error": "",
    })


def rewards_snapshot(progress: int) -> dict:
    return {
        "isRewardsUser": True,
        "userInfo": {
            "errorCode": 0,
            "balance": 8553,
            "promotions": [
                {"name": "level_info", "attributes": {"points_per_pc_search": 3, "todays_points": progress}},
                {"name": "PC_Search", "attributes": {"type": "search", "progress": progress, "max": 60, "complete": progress >= 60}},
            ],
        },
    }


class StorageTests(unittest.TestCase):
    def setUp(self) -> None:
        shutil.rmtree(TEMP, ignore_errors=True)
        self.storage = Storage(TEMP)

    def tearDown(self) -> None:
        shutil.rmtree(TEMP, ignore_errors=True)

    def test_settings_are_clamped(self) -> None:
        settings = self.storage.save_settings({
            **DEFAULT_SETTINGS,
            "search_count": 999,
            "search_delay_min": 50,
            "search_delay_max": 3,
            "theme": "invalid",
        })
        self.assertEqual(settings["search_count"], 50)
        self.assertEqual(settings["search_delay_max"], 50)
        self.assertEqual(settings["theme"], "system")

    def test_state_rollover(self) -> None:
        state = new_state()
        state["date"] = "2000-01-01"
        state["overall"] = "done"
        self.storage.save_state(state)
        loaded = self.storage.load_state()
        self.assertEqual(loaded["date"], today_string())
        self.assertEqual(loaded["overall"], "idle")

    def test_auth_dpapi_roundtrip(self) -> None:
        expected = {"access_token": "unit-test-access", "refresh_token": "unit-test-refresh", "issued_at": 123}
        self.storage.save_auth(expected)
        self.assertEqual(self.storage.load_auth(), expected)
        self.assertNotIn(b"unit-test-access", self.storage.auth_path.read_bytes())

    def test_legacy_connected_status_requires_fresh_detection(self) -> None:
        self.storage._write_json(self.storage.account_status_path, {
            "connected": True, "balance": 8553, "checked_at": "2026-12-26T02:30:00", "error": "",
        })
        status = self.storage.load_account_status()
        self.assertTrue(status["logged_in"])
        self.assertFalse(status["detected"])
        self.assertFalse(status["connected"])
        self.assertEqual(status["checked_at"], "")


class ParsingTests(unittest.TestCase):
    def test_custom_words(self) -> None:
        self.assertEqual(parse_custom_words("人工智能，科技; 冬季\n科技"), ["人工智能", "科技", "冬季"])

    def test_trends_titles(self) -> None:
        xml = """<rss><channel><item><ht:news_item_title xmlns:ht='https://trends.google.com/trending/rss'>A &amp; B</ht:news_item_title></item></channel></rss>"""
        self.assertEqual(parse_trends_titles(xml), ["A & B"])

    def test_activity_response(self) -> None:
        text = json.dumps({"response": {"activity": {"p": 5}, "isDuplicate": False, "balance": 100}})
        self.assertEqual(AppTaskService.parse_activity_response(text)["points"], 5)

    def test_read_progress(self) -> None:
        text = json.dumps({"response": {"promotions": [{"attributes": {"offerid": "ENUS_readarticle3_30points", "progress": "3", "max": "10"}}]}})
        self.assertEqual(AppTaskService.parse_read_progress(text), {"current": 3, "total": 10})

    def test_task_counts(self) -> None:
        tasks = [
            {"completed": True, "locked": False},
            {"completed": False, "locked": False},
            {"completed": False, "locked": False},
        ]
        current, total, incomplete = RewardsTasks._counts("daily", tasks)
        self.assertEqual((current, total, len(incomplete)), (1, 3, 2))
        more = tasks + [{"completed": True, "locked": False}, {"completed": False, "locked": False}]
        current, total, incomplete = RewardsTasks._counts("earn", more)
        self.assertEqual((current, total, len(incomplete)), (2, 5, 3))

    def test_required_stage_order(self) -> None:
        self.assertEqual(STAGE_ORDER, ["daily_activities", "daily_tasks", "app_checkin", "app_read", "search"])


    def test_required_stage_order(self) -> None:
        self.assertEqual(STAGE_ORDER, ["daily_activities", "daily_tasks", "app_checkin", "app_read", "search"])

    def test_server_search_progress_57_of_60(self) -> None:
        result = parse_rewards_snapshot(rewards_snapshot(57))
        self.assertEqual(result["balance"], 8553)
        self.assertEqual(result["search"]["current"], 19)
        self.assertEqual(result["search"]["total"], 20)
        self.assertEqual(result["search"]["remaining"], 1)
        self.assertFalse(result["search"]["complete"])


@unittest.skip("多账号功能暂时停用，保留测试供后续恢复")
class AccountTests(unittest.TestCase):
    def test_accounts_have_isolated_profiles_and_start_in_parallel(self) -> None:
        data_dir = ROOT / "tests" / "_temp" / "accounts"
        shutil.rmtree(data_dir, ignore_errors=True)
        manager = AccountManager(data_dir)
        try:
            self.assertEqual(manager.storage_for("default").root, manager.root)
            with patch.object(manager, "_launch", return_value=True) as launch:
                account_id = manager.add_account("工作账号")
                launch.reset_mock()
                started = manager.start()
                self.assertEqual(set(started), {"default", account_id})
                self.assertEqual(launch.call_count, 2)
                self.assertTrue(all(call.args[1] == "run" for call in launch.call_args_list))
            self.assertNotEqual(manager.storage_for(account_id).root, manager.root)
            self.assertEqual(manager.storage_for(account_id).settings_path, manager.root / "settings.json")
            manager.rename_account(account_id, "并行账号")
            self.assertEqual(manager.account(account_id)["name"], "并行账号")
            isolated_root = manager.storage_for(account_id).root
            manager.remove_account(account_id)
            self.assertTrue(isolated_root.exists())
            self.assertNotIn(account_id, [item["id"] for item in manager.get_state()["accounts"]])
        finally:
            shutil.rmtree(data_dir, ignore_errors=True)


class SearchTests(unittest.TestCase):
    def test_failed_navigation_does_not_count_as_completed(self) -> None:
        data_dir = ROOT / "tests" / "_temp" / "search"
        shutil.rmtree(data_dir, ignore_errors=True)
        storage = Storage(data_dir)
        settings = storage.load_settings()
        settings.update({"search_count": 1, "search_delay_min": 3, "search_delay_max": 3})
        storage.save_settings(settings)
        runner = TaskRunner(storage)

        class FakeBrowser:
            def __init__(self) -> None:
                self.calls = 0

            def navigate(self, _url: str, timeout: int = 0) -> str:
                self.calls += 1
                if self.calls == 1:
                    raise TimeoutError("simulated")
                return "https://cn.bing.com/search?q=test"

            def evaluate(self, _script: str) -> bool:
                return True

        fake = FakeBrowser()
        runner.browser = fake
        try:
            with patch("runner.get_search_words", return_value=["测试词"]):
                runner._run_search()
            self.assertEqual(fake.calls, 2)
            self.assertEqual(runner.get_state()["stages"]["search"]["current"], 1)
            self.assertEqual(runner.get_state()["stages"]["search"]["status"], "done")
        finally:
            shutil.rmtree(data_dir, ignore_errors=True)


    def test_server_progress_runs_only_missing_search(self) -> None:
        data_dir = ROOT / "tests" / "_temp" / "server-search"
        shutil.rmtree(data_dir, ignore_errors=True)
        runner = TaskRunner(Storage(data_dir))

        class FakeBrowser:
            def __init__(self) -> None:
                self.calls = 0

            def navigate(self, _url: str, timeout: int = 0) -> str:
                self.calls += 1
                return "https://cn.bing.com/search?q=test"

            def evaluate(self, _script: str) -> bool:
                return True

            def get_rewards_snapshot(self, interactive: bool = True) -> dict:
                return parse_rewards_snapshot(rewards_snapshot(60 if self.calls else 57))

        fake = FakeBrowser()
        runner.browser = fake
        try:
            with patch("runner.get_search_words", return_value=["测试词"]):
                runner._run_search()
            stage = runner.get_state()["stages"]["search"]
            self.assertEqual(fake.calls, 1)
            self.assertEqual(stage["current"], 20)
            self.assertEqual(stage["total"], 20)
            self.assertEqual(stage["status"], "done")
            self.assertIn("60/60", stage["text"])
        finally:
            shutil.rmtree(data_dir, ignore_errors=True)


class RunnerOrderTests(unittest.TestCase):
    def test_full_pipeline_order_and_completion(self) -> None:
        data_dir = ROOT / "tests" / "_temp" / "runner"
        shutil.rmtree(data_dir, ignore_errors=True)
        storage = Storage(data_dir)
        mark_ready(storage)
        runner = TaskRunner(storage)
        calls = []

        class FakeRewards:
            def run(self, kind, progress):
                calls.append("daily_activities" if kind == "daily" else "daily_tasks")
                progress(status="done", current=1, total=1, text="完成")

        class FakeApp:
            def run_checkin(self, progress):
                calls.append("app_checkin")
                progress(status="done", current=1, total=1, text="完成")

            def run_read(self, progress):
                calls.append("app_read")
                progress(status="done", current=1, total=1, text="完成")

        app = FakeApp()
        runner.rewards = FakeRewards()
        runner._app_service = lambda: app
        runner._run_search = lambda: (calls.append("search"), runner._update_stage("search", status="done", current=1, total=1, text="完成"))
        try:
            runner.start()
            runner._thread.join(timeout=5)
            self.assertEqual(calls, STAGE_ORDER)
            state = runner.get_state()
            self.assertEqual(state["overall"], "done")
            self.assertFalse(state["running"])
        finally:
            shutil.rmtree(data_dir, ignore_errors=True)


class RecheckTests(unittest.TestCase):
    def test_recheck_does_not_reset_search_count(self) -> None:
        data_dir = ROOT / "tests" / "_temp" / "recheck"
        shutil.rmtree(data_dir, ignore_errors=True)
        storage = Storage(data_dir)
        mark_ready(storage)
        state = new_state()
        state["stages"]["search"].update({"current": 19, "total": 20, "status": "warning", "text": "57/60"})
        storage.save_state(state)
        runner = TaskRunner(storage)
        seen = []

        class FakeRewards:
            def run(self, kind, progress):
                progress(status="done", current=1, total=1, text="完成")

        class FakeApp:
            def run_checkin(self, progress):
                progress(status="done", current=1, total=1, text="完成")

            def run_read(self, progress):
                progress(status="done", current=1, total=1, text="完成")

        app = FakeApp()
        runner.rewards = FakeRewards()
        runner._app_service = lambda: app

        def check_search():
            seen.append(runner._state["stages"]["search"]["current"])
            runner._update_stage("search", status="done", current=20, total=20, text="完成")

        runner._run_search = check_search
        try:
            runner.start()
            runner._thread.join(timeout=5)
            self.assertEqual(seen, [19])
        finally:
            shutil.rmtree(data_dir, ignore_errors=True)


class CheckinRepeatTests(unittest.TestCase):
    def setUp(self) -> None:
        self.data_dir = ROOT / "tests" / "_temp" / "checkin-repeat"
        shutil.rmtree(self.data_dir, ignore_errors=True)
        self.storage = Storage(self.data_dir)

    def tearDown(self) -> None:
        shutil.rmtree(self.data_dir, ignore_errors=True)

    def _service(self, report):
        service = AppTaskService(self.storage, browser=None, stop_event=threading.Event())
        service._report = report
        return service

    def test_repeat_run_queries_microsoft_even_with_today_cache(self) -> None:
        self.storage.save_app_progress({"checkin": {"date": today_string(), "points": 10}})
        events: list[dict] = []
        calls: list[tuple] = []

        def fake_report(activity_type, offer_id=None):
            calls.append((activity_type, offer_id))
            return {"points": 0, "duplicate": True, "balance": 8683}

        self._service(fake_report).run_checkin(lambda **kw: events.append(kw))
        self.assertEqual(calls, [(103, None)])
        self.assertEqual(events[0]["status"], "running")
        self.assertIn("核对", events[0]["text"])
        self.assertEqual(events[-1]["status"], "done")
        self.assertEqual(events[-1]["text"], "今日已签到 · 已向微软核对 · +10 积分")
        saved = self.storage.load_app_progress()["checkin"]
        self.assertEqual(saved["date"], today_string())
        self.assertEqual(saved["points"], 10)
        self.assertTrue(saved.get("verified_at"))

    def test_repeat_run_records_points_when_server_awards_them(self) -> None:
        self.storage.save_app_progress({"checkin": {"date": today_string(), "points": 0}})
        events: list[dict] = []
        service = self._service(lambda *_a, **_kw: {"points": 10, "duplicate": False, "balance": 8693})
        service.run_checkin(lambda **kw: events.append(kw))
        self.assertEqual(events[-1]["status"], "done")
        self.assertEqual(events[-1]["text"], "签到成功 · +10 积分")
        self.assertEqual(self.storage.load_app_progress()["checkin"]["points"], 10)

    def test_repeat_verification_failure_keeps_cached_day_with_warning(self) -> None:
        self.storage.save_app_progress({"checkin": {"date": today_string(), "points": 0}})
        events: list[dict] = []

        def fail(*_a, **_kw):
            raise RuntimeError("HTTP 503")

        self._service(fail).run_checkin(lambda **kw: events.append(kw))
        self.assertEqual(events[-1]["status"], "warning")
        self.assertIn("今日已签到", events[-1]["text"])
        self.assertIn("核对失败", events[-1]["text"])
        self.assertEqual(self.storage.load_app_progress()["checkin"]["date"], today_string())

    def test_first_run_failure_and_login_required_still_raise(self) -> None:
        events: list[dict] = []

        def fail(*_a, **_kw):
            raise RuntimeError("HTTP 503")

        with self.assertRaises(RuntimeError):
            self._service(fail).run_checkin(lambda **kw: events.append(kw))

        self.storage.save_app_progress({"checkin": {"date": today_string(), "points": 5}})

        def login_required(*_a, **_kw):
            raise LoginRequired("APP 授权已失效，请重新登录账号")

        with self.assertRaises(LoginRequired):
            self._service(login_required).run_checkin(lambda **kw: events.append(kw))


if __name__ == "__main__":
    unittest.main(verbosity=2)
