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

import streamplanner_golive as golive  # noqa: E402


class TestGolive(unittest.TestCase):
    def test_golive_path_never_touches_obs_or_dante(self):
        for module in (golive, __import__("youtube_live"), __import__("vk_live"),
                       __import__("rutube_live"), __import__("http_api")):
            with open(module.__file__, encoding="utf-8") as fh: source = fh.read()
            for forbidden in ("obs_targets", "obs_stream", "obs64.exe", "ctypes", "Dante", "dante"):
                self.assertNotIn(forbidden, source, "%s must not reference %s" % (module.__name__, forbidden))

    def test_load_event_for_matching_time(self):
        when = datetime.datetime(2026, 12, 20, 10, 0)
        state = {"events": [{"template_id": "sunday", "when": when.isoformat(),
                             "platforms": {"vk": {"broadcast_id": "channel/sl_1"}}}]}
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "app-state.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(state, fh)
            with mock.patch.object(golive, "STATE_PATH", path):
                self.assertEqual(golive.load_event(when), {"vk": "channel/sl_1"})
                self.assertEqual(golive.load_event(when + datetime.timedelta(hours=1)), {})

    def test_run_golive_calls_each_platform_directly(self):
        adapters = {"vk": mock.Mock(), "rutube": mock.Mock(), "youtube": mock.Mock()}
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(golive, "LOG_PATH", os.path.join(tmp, "g.log")), \
                    mock.patch.object(golive, "load_event", return_value={
                        "vk": "channel/sl_1", "rutube": "rt-1", "youtube": "yt-1"}), \
                    mock.patch("vk_live.VKPlatform", return_value=adapters["vk"]), \
                    mock.patch("rutube_live.RutubePlatform", return_value=adapters["rutube"]), \
                    mock.patch("youtube_live.YouTubePlatform", return_value=adapters["youtube"]):
                self.assertTrue(golive.run_golive(datetime.datetime(2026, 12, 20, 10, 0)))
            adapters["vk"].go_live.assert_called_once_with("channel/sl_1")
            adapters["rutube"].go_live.assert_called_once_with("rt-1")
            adapters["youtube"].go_live.assert_called_once_with("yt-1")

    def test_partial_failure_keeps_task_for_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapters = {"vk": mock.Mock(), "rutube": mock.Mock(), "youtube": mock.Mock()}
            adapters["youtube"].go_live.side_effect = RuntimeError("invalidTransition")
            with mock.patch.object(golive, "LOG_PATH", os.path.join(tmp, "g.log")), \
                    mock.patch.object(golive, "load_event", return_value={
                        "vk": "channel/sl_1", "rutube": "rt-1", "youtube": "yt-1"}), \
                    mock.patch("vk_live.VKPlatform", return_value=adapters["vk"]), \
                    mock.patch("rutube_live.RutubePlatform", return_value=adapters["rutube"]), \
                    mock.patch("youtube_live.YouTubePlatform", return_value=adapters["youtube"]):
                self.assertFalse(golive.run_golive(datetime.datetime(2026, 12, 20, 10, 0)))


if __name__ == "__main__":
    unittest.main()
