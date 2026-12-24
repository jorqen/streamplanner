# -*- coding: utf-8 -*-
import json
import os
import sys
import tempfile
import unittest

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
sys.path.insert(0, SCRIPTS)

import obs_targets  # noqa: E402


class TestObsTargets(unittest.TestCase):
    def _config(self, root):
        directory = os.path.join(root, "obs-studio", "basic", "profiles", "Трансляции")
        os.makedirs(directory)
        with open(os.path.join(directory, "obs-multi-rtmp.json"), "w",
                  encoding="utf-8") as handle:
            json.dump({"targets": [
                {"id": "vk-id", "name": "VK",
                 "service-param": {"server": "rtmp://vsu.mycdn.me/input/", "key": "old", "use_auth": True}},
                {"id": "rt-id", "name": "RUTUBE",
                 "service-param": {"server": "rtmp://rtmp-lb-a.dth.rutube.ru/live_push", "key": "rt-old"}},
            ]}, handle, ensure_ascii=False)
        with open(os.path.join(directory, "service.json"), "w", encoding="utf-8") as handle:
            json.dump({"type": "rtmp_custom", "settings": {
                "server": "yt-old", "key": "yt-old", "use_auth": True}}, handle, ensure_ascii=False)
        return directory

    def _read(self, directory, name):
        with open(os.path.join(directory, name), encoding="utf-8") as fh:
            return json.load(fh)

    def test_updates_only_changed_keys_and_preserves_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = self._config(tmp)
            results = obs_targets.update_targets({
                "VK": ("rtmp://vsu.mycdn.me/input/", "new-key"),
                "YouTube": ("yt-old", "yt-old"),
                "RUTUBE": ("rtmp://rtmp-lb-a.ntv.rutube.ru/live_push", "rt-old"),
            }, appdata=tmp, running_check=lambda: False)
            self.assertEqual(results, {"VK": "updated", "YouTube": "unchanged",
                                       "RUTUBE": "unchanged"})
            multi = self._read(directory, "obs-multi-rtmp.json")
            self.assertEqual(multi["targets"][0]["id"], "vk-id")
            self.assertEqual(multi["targets"][0]["service-param"]["key"], "new-key")
            self.assertFalse(multi["targets"][0]["service-param"]["use_auth"])
            self.assertEqual(multi["targets"][1]["id"], "rt-id")
            service = self._read(directory, "service.json")
            self.assertEqual(service["settings"]["server"], "yt-old")

    def test_matching_keys_do_not_touch_files_or_check_process(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = self._config(tmp)
            before = self._read(directory, "obs-multi-rtmp.json")
            results = obs_targets.update_targets(
                {"VK": ("rtmp://vsu.mycdn.me/input/", "old")},
                appdata=tmp,
                running_check=lambda: (_ for _ in ()).throw(AssertionError("no check")))
            self.assertEqual(results, {"VK": "unchanged"})
            self.assertEqual(self._read(directory, "obs-multi-rtmp.json"), before)

    def test_running_obs_restarts_once_on_key_change(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            directory = self._config(tmp)
            close = mock.Mock()
            launch = mock.Mock()
            results = obs_targets.update_targets(
                {"VK": ("rtmp://vsu.mycdn.me/input/", "new")},
                appdata=tmp, running_check=lambda: True,
                close_obs=close, launch_obs=launch)
            self.assertEqual(results, {"VK": "updated"})
            close.assert_called_once()
            launch.assert_called_once_with("Трансляции")
            self.assertEqual(
                self._read(directory, "obs-multi-rtmp.json")["targets"][0]["service-param"]["key"],
                "new")

    def test_missing_output_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._config(tmp)
            results = obs_targets.update_targets(
                {"OK": ("srv", "key")}, appdata=tmp, running_check=lambda: False)
            self.assertEqual(results, {"OK": "missing"})

    def test_describe_keys(self):
        self.assertIn("ключи обновлены (VK)",
                      obs_targets.describe_keys({"VK": "updated", "RUTUBE": "unchanged"}))


if __name__ == "__main__":
    unittest.main()
