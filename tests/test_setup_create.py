# -*- coding: utf-8 -*-
import datetime
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
sys.path.insert(0, SCRIPTS)

from streamplanner_core import BroadcastInfo  # noqa: E402
from streamplanner_setup import (build_golive_task_xml, open_stream_cards,  # noqa: E402
                                 save_event, schedule_golive)


class TestState(unittest.TestCase):
    def test_event_replaced_by_template_and_time(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "state.json")
            when = datetime.datetime(2026, 11, 29, 10, 0)
            info = BroadcastInfo("youtube", "yt-1", "admin", True)
            save_event(path, "sunday", when, {"youtube": info})
            info2 = BroadcastInfo("youtube", "yt-1", "admin", False)
            save_event(path, "sunday", when, {"youtube": info2})
            state = json.load(open(path, encoding="utf-8"))
            self.assertEqual(len(state["events"]), 1)
            self.assertFalse(state["events"][0]["platforms"]["youtube"]["created"])
            self.assertEqual(state["last_template"], "sunday")


class TestOpenStreamCards(unittest.TestCase):
    def test_opens_each_card_in_platform_order(self):
        results = {
            "rutube": BroadcastInfo("rutube", "rt-1", "https://studio.rutube.ru/stream/rt-1", True),
            "youtube": BroadcastInfo("youtube", "yt-1", "https://studio.youtube.com/yt-1", True),
            "vk": BroadcastInfo("vk", "sl_1", "https://cabinet.vkvideo.ru/sl_1", True),
        }
        opened = []
        open_stream_cards(results, opener=opened.append)
        self.assertEqual(opened, [
            "https://studio.youtube.com/yt-1",
            "https://cabinet.vkvideo.ru/sl_1",
            "https://studio.rutube.ru/stream/rt-1",
        ])

    def test_skips_missing_platforms(self):
        opened = []
        open_stream_cards({}, opener=opened.append)
        self.assertEqual(opened, [])


class TestNoObs(unittest.TestCase):
    def test_setup_has_no_obs_control(self):
        import streamplanner_setup
        source = open(streamplanner_setup.__file__, encoding="utf-8").read()
        self.assertNotIn("StartStream", source)
        self.assertNotIn("StopStream", source)


class TestCreateObsConfiguration(unittest.TestCase):
    def _args(self, test):
        import types
        return types.SimpleNamespace(
            template="sunday", when="2027-01-01 10:00", test=test)

    def _run(self, test):
        import streamplanner_setup
        youtube = BroadcastInfo("youtube", "yt-1", "admin", True)
        vk = BroadcastInfo("vk", "channel/sl_1", "admin", True)
        platforms = {"vk": mock.Mock()}
        platforms["vk"].credentials.return_value = ("server", "key")
        with mock.patch.object(streamplanner_setup, "build_platforms", return_value=platforms), \
                mock.patch("streamplanner_core.create_broadcasts", return_value=(
                    {"youtube": youtube, "vk": vk}, {})), \
                mock.patch.object(streamplanner_setup, "save_event"), \
                mock.patch.object(streamplanner_setup, "schedule_golive", return_value="task"), \
                mock.patch.object(streamplanner_setup, "open_stream_cards") as open_cards, \
                mock.patch.object(streamplanner_setup.obs_targets, "update_vk_target") as update:
            result = streamplanner_setup.run_create(self._args(test))
        return result, update, open_cards

    def test_create_configures_vk_input(self):
        result, update, _ = self._run(test=False)
        self.assertEqual(result, 0)
        update.assert_called_once_with("server", "key")

    def test_hidden_card_does_not_touch_working_obs(self):
        result, update, _ = self._run(test=True)
        self.assertEqual(result, 0)
        update.assert_not_called()

    def test_create_opens_card_pages_in_browser(self):
        result, _, open_cards = self._run(test=False)
        self.assertEqual(result, 0)
        open_cards.assert_called_once()

    def test_hidden_card_does_not_open_browser(self):
        result, _, open_cards = self._run(test=True)
        self.assertEqual(result, 0)
        open_cards.assert_not_called()


class TestGoliveTaskXml(unittest.TestCase):
    def test_xml_has_wake_and_missed_start(self):
        when = datetime.datetime(2026, 11, 29, 10, 0)
        xml = build_golive_task_xml(when, "StreamPlanner-GoLive-Test")
        self.assertIn("<StartBoundary>2026-11-29T10:00:00</StartBoundary>", xml)
        self.assertIn("<WakeToRun>true</WakeToRun>", xml)
        self.assertIn("<StartWhenAvailable>true</StartWhenAvailable>", xml)
        self.assertIn("<Interval>PT1M</Interval>", xml)
        self.assertIn("<Duration>PT10M</Duration>", xml)
        self.assertIn("streamplanner_golive.py", xml)
        self.assertIn('streamplanner_golive.py" --when "2026-11-29 10:00"', xml)
        self.assertIn("--task-name", xml)
        self.assertIn("<LogonType>InteractiveToken</LogonType>", xml)

    def test_schedule_registers_xml_task(self):
        captured = {}

        def runner(args, **kwargs):
            captured["args"] = args
            xml_path = args[args.index("/XML") + 1]
            with open(xml_path, encoding="utf-16") as fh:
                captured["xml"] = fh.read()
            return mock.Mock(returncode=0)

        when = datetime.datetime(2026, 11, 29, 10, 0)
        task_name = schedule_golive(when, "StreamPlanner-GoLive-Test", runner=runner)
        self.assertEqual(task_name, "StreamPlanner-GoLive-Test")
        self.assertEqual(captured["args"][0], "schtasks")
        self.assertIn("/Create", captured["args"])
        self.assertIn("WakeToRun", captured["xml"])

    def test_schedule_failure_raises(self):
        runner = mock.Mock(return_value=mock.Mock(returncode=1, stdout=b"", stderr=b"denied"))
        when = datetime.datetime(2026, 11, 29, 10, 0)
        with self.assertRaises(RuntimeError):
            schedule_golive(when, "StreamPlanner-GoLive-Test", runner=runner)
