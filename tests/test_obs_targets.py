# -*- coding: utf-8 -*-
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
sys.path.insert(0, SCRIPTS)

import obs_targets  # noqa: E402


class TestObsTargets(unittest.TestCase):
    def _config(self, root):
        directory = os.path.join(root, "obs-studio", "basic", "profiles", "Трансляции")
        os.makedirs(directory)
        path = os.path.join(directory, "obs-multi-rtmp.json")
        original = {
            "targets": [
                {"id": "vk-id", "name": "VK", "service-param": {
                    "server": "old-server", "key": "old-key", "use_auth": True}},
                {"id": "yt-id", "name": "YouTube", "service-param": {
                    "server": "yt-server", "key": "yt-key"}},
            ]
        }
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(original, handle, ensure_ascii=False)
        return path, original

    def test_update_preserves_output_id_and_other_targets(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, original = self._config(tmp)
            close = mock.Mock()
            launch = mock.Mock()
            obs_targets.update_vk_target(
                "new-server", "new-key", appdata=tmp,
                running_check=lambda: False,
                stream_active_check=lambda: False,
                close_obs=close, launch_obs=launch)
            with open(path, encoding="utf-8") as handle:
                updated = json.load(handle)
            vk = updated["targets"][0]
            self.assertEqual(vk["id"], "vk-id")
            self.assertEqual(vk["service-param"]["server"], "new-server")
            self.assertEqual(vk["service-param"]["key"], "new-key")
            self.assertFalse(vk["service-param"]["use_auth"])
            self.assertEqual(updated["targets"][1], original["targets"][1])
            self.assertEqual(len(updated["targets"]), 2)
            close.assert_not_called()
            launch.assert_not_called()
            self.assertFalse(os.path.exists(path + ".streamplanner-backup"))

    def test_running_inactive_obs_is_closed_and_relaunched(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._config(tmp)
            close = mock.Mock()
            launch = mock.Mock()
            obs_targets.update_vk_target(
                "new-server", "new-key", appdata=tmp,
                running_check=lambda: True,
                stream_active_check=lambda: False,
                close_obs=close, launch_obs=launch)
            close.assert_called_once()
            launch.assert_called_once()

    def test_active_stream_is_not_interrupted(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, original = self._config(tmp)
            close = mock.Mock()
            launch = mock.Mock()
            with self.assertRaisesRegex(RuntimeError, "уже вещает"):
                obs_targets.update_vk_target(
                    "new-server", "new-key", appdata=tmp,
                    running_check=lambda: True,
                    stream_active_check=lambda: True,
                    close_obs=close, launch_obs=launch)
            with open(path, encoding="utf-8") as handle:
                unchanged = json.load(handle)
            self.assertEqual(unchanged, original)
            close.assert_not_called()
            launch.assert_not_called()

    def test_same_key_is_noop(self):
        import obs_targets, tempfile, json, os
        with tempfile.TemporaryDirectory() as tmp:
            cfg_dir = os.path.join(tmp, "obs-studio", "basic", "profiles",
                                   "Трансляции")
            os.makedirs(cfg_dir)
            path = os.path.join(cfg_dir, "obs-multi-rtmp.json")
            cfg = {"targets": [{"id": 7, "name": "VK",
                                "service-param": {"server": "rtmp://s", "key": "k"}}]}
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(cfg, fh)
            calls = []

            def boom():
                calls.append(1)
                raise AssertionError("must not be called")

            result = obs_targets.update_vk_target(
                "rtmp://s", "k", profile="Трансляции", appdata=tmp,
                running_check=boom, stream_active_check=boom,
                close_obs=boom, launch_obs=boom)
            self.assertEqual(result, "unchanged")
            self.assertEqual(calls, [])
