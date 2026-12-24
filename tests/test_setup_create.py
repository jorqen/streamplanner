# -*- coding: utf-8 -*-
import contextlib
import datetime
import io
import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
sys.path.insert(0, SCRIPTS)

import streamplanner_setup as setup  # noqa: E402
from streamplanner_core import BroadcastInfo  # noqa: E402


class TestState(unittest.TestCase):
    def test_save_event_merges_without_losing_platforms(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "state.json")
            when = datetime.datetime(2026, 12, 20, 10, 0)
            setup.save_event(path, "sunday", when, {
                "youtube": BroadcastInfo("youtube", "yt-1", "admin", True)})
            setup.save_event(path, "sunday", when, {
                "vk": BroadcastInfo("vk", "channel/sl_1", "admin", True)})
            with open(path, encoding="utf-8") as fh:
                state = json.load(fh)
            self.assertEqual(len(state["events"]), 1)
            self.assertEqual(set(state["events"][0]["platforms"]), {"youtube", "vk"})
            existing = setup.load_existing_event(path, "sunday", when)
            self.assertEqual(existing["youtube"].broadcast_id, "yt-1")
            self.assertEqual(existing["vk"].broadcast_id, "channel/sl_1")

    def test_opens_cards_in_platform_order(self):
        opened = []
        setup.open_stream_cards({
            "rutube": BroadcastInfo("rutube", "rt", "rt-url", True),
            "youtube": BroadcastInfo("youtube", "yt", "yt-url", True),
            "vk": BroadcastInfo("vk", "vk", "vk-url", True),
        }, opener=opened.append)
        self.assertEqual(opened, ["yt-url", "vk-url", "rt-url"])


class TestGoliveTaskXml(unittest.TestCase):
    def test_xml_has_wake_and_missed_start(self):
        xml = setup.build_golive_task_xml(datetime.datetime(2026, 12, 20, 10, 0),
                                          "StreamPlanner-GoLive-Test")
        self.assertIn("<StartBoundary>2026-12-20T10:00:00</StartBoundary>", xml)
        self.assertIn("<WakeToRun>true</WakeToRun>", xml)
        self.assertIn("<StartWhenAvailable>true</StartWhenAvailable>", xml)
        self.assertIn("--task-name", xml)

    def test_schedule_registers_xml_task(self):
        captured = {}

        def runner(args, **kwargs):
            xml_path = args[args.index("/XML") + 1]
            with open(xml_path, encoding="utf-16") as fh:
                captured["xml"] = fh.read()
            return mock.Mock(returncode=0)

        name = setup.schedule_golive(datetime.datetime(2026, 12, 20, 10, 0), runner=runner)
        self.assertEqual(name, "StreamPlanner-GoLive-20261220-1000")
        self.assertIn("WakeToRun", captured["xml"])


class TestRunCreate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state_path = os.path.join(self.tmp.name, "app-state.json")
        self.log_path = os.path.join(self.tmp.name, "setup.log")
        self.platforms = {name: mock.Mock() for name in ("youtube", "vk", "rutube")}
        for name, adapter in self.platforms.items():
            adapter.credentials.return_value = ("rtmp://srv", "key-" + name)

    def tearDown(self):
        self.tmp.cleanup()

    def _args(self):
        return types.SimpleNamespace(template="sunday", when="2027-01-01 10:00")

    def _run(self, create_side_effect, status_env=True):
        buf = io.StringIO()
        with mock.patch.object(setup, "STATE_PATH", self.state_path), \
                mock.patch.object(setup, "LOG_PATH", self.log_path), \
                mock.patch.object(setup, "build_platforms", return_value=self.platforms), \
                mock.patch("streamplanner_core.create_broadcasts", side_effect=create_side_effect), \
                mock.patch.object(setup, "open_stream_cards") as cards, \
                mock.patch.object(setup, "schedule_golive", return_value="task"), \
                mock.patch.object(setup.obs_targets, "update_targets",
                                  return_value={"VK": "unchanged"}) as update, \
                mock.patch.dict(os.environ, {"STREAMPLANNER_STATUS": "1" if status_env else "0"}), \
                contextlib.redirect_stdout(buf):
            rc = setup.run_create(self._args())
        return rc, buf.getvalue(), update, cards

    def test_success_saves_state_and_schedules(self):
        info = BroadcastInfo("vk", "channel/sl_1", "admin", True)
        rc, out, update, cards = self._run(lambda *a, **k: ({"vk": info}, {}))
        self.assertEqual(rc, 0)
        self.assertIn('"step": "obs", "state": "done"', out)
        self.assertIn('"step": "task", "state": "done"', out)
        self.assertIn('"step": "finish", "ok": true', out)
        update.assert_called_once_with({"VK": ("rtmp://srv", "key-vk")})
        cards.assert_not_called()

    def test_open_studio_flag_opens_cards_in_default_browser(self):
        info = BroadcastInfo("vk", "channel/sl_1", "admin", True)
        args = self._args()
        args.open_studio = True
        buf = io.StringIO()
        with mock.patch.object(setup, "STATE_PATH", self.state_path), \
                mock.patch.object(setup, "LOG_PATH", self.log_path), \
                mock.patch.object(setup, "build_platforms", return_value=self.platforms), \
                mock.patch("streamplanner_core.create_broadcasts", return_value=({"vk": info}, {})), \
                mock.patch.object(setup, "open_stream_cards") as cards, \
                mock.patch.object(setup, "schedule_golive", return_value="task"), \
                mock.patch.object(setup.obs_targets, "update_targets", return_value={}), \
                contextlib.redirect_stdout(buf):
            rc = setup.run_create(args)
        self.assertEqual(rc, 0)
        cards.assert_called_once_with({"vk": info})
        existing = setup.load_existing_event(
            self.state_path, "sunday", datetime.datetime(2027, 1, 1, 10, 0))
        self.assertIn("vk", existing)

    def test_partial_failure_still_updates_obs_and_task(self):
        info = BroadcastInfo("youtube", "yt-1", "admin", True)
        rc, out, update, _ = self._run(lambda *a, **k: ({"youtube": info}, {"vk": "quota"}))
        self.assertEqual(rc, 1)
        self.assertIn('"step": "obs", "state": "done"', out)
        self.assertIn('"step": "task", "state": "done"', out)
        update.assert_called_once_with({"YouTube": ("rtmp://srv", "key-youtube")})
        existing = setup.load_existing_event(
            self.state_path, "sunday", datetime.datetime(2027, 1, 1, 10, 0))
        self.assertEqual(existing["youtube"].broadcast_id, "yt-1")

    def test_obs_failure_is_warning_not_crash(self):
        info = BroadcastInfo("vk", "channel/sl_1", "admin", True)
        with mock.patch.object(setup, "STATE_PATH", self.state_path), \
                mock.patch.object(setup, "LOG_PATH", self.log_path), \
                mock.patch.object(setup, "build_platforms", return_value=self.platforms), \
                mock.patch("streamplanner_core.create_broadcasts", return_value=({"vk": info}, {})), \
                mock.patch.object(setup, "open_stream_cards"), \
                mock.patch.object(setup, "schedule_golive", return_value="task"), \
                mock.patch.object(setup.obs_targets, "update_targets",
                                  side_effect=RuntimeError("OBS busy")), \
                mock.patch.dict(os.environ, {"STREAMPLANNER_STATUS": "1"}):
            rc = setup.run_create(self._args())
        self.assertEqual(rc, 0)

    def test_already_saved_event_reuses_ids(self):
        when = datetime.datetime(2027, 1, 1, 10, 0)
        setup.save_event(self.state_path, "sunday", when, {
            "vk": BroadcastInfo("vk", "channel/sl_1", "admin", True)})
        captured = {}

        def fake_create(platforms, template, when, existing=None, on_progress=None):
            captured.update(existing)
            return existing, {}

        with mock.patch.object(setup, "STATE_PATH", self.state_path), \
                mock.patch.object(setup, "LOG_PATH", self.log_path), \
                mock.patch.object(setup, "build_platforms", return_value=self.platforms), \
                mock.patch("streamplanner_core.create_broadcasts", side_effect=fake_create), \
                mock.patch.object(setup, "open_stream_cards"), \
                mock.patch.object(setup, "schedule_golive", return_value="task"), \
                mock.patch.object(setup.obs_targets, "update_targets", return_value={}):
            setup.run_create(self._args())
        self.assertIn("vk", captured)


if __name__ == "__main__":
    unittest.main()
