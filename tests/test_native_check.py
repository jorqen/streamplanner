# -*- coding: utf-8 -*-
import datetime
import os
import sys
import unittest
from unittest import mock

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
sys.path.insert(0, SCRIPTS)

from streamplanner_check import run_native_check, wait_for  # noqa: E402
from streamplanner_core import BroadcastInfo  # noqa: E402


class TestNativeCheck(unittest.TestCase):
    def test_no_manual_transition_and_cleanup_on_early_live(self):
        platform = mock.Mock()
        platform.name = "youtube"
        platform.ensure_broadcast.return_value = BroadcastInfo("youtube", "id-1", "admin", True)
        platform.get_broadcast.return_value = mock.Mock(preview=True, live=True,
                                                        finished=False, recording_url=None)
        obs = mock.Mock()
        wait = mock.Mock()
        template = {"id": "sunday", "common": {"title": "T"}, "youtube": {},
                    "vk": {}, "rutube": {}}
        with self.assertRaisesRegex(RuntimeError, "раньше расписания"):
            run_native_check({"youtube": platform}, template,
                             datetime.datetime(2026, 11, 29, 10, 0), obs, wait=wait)
        platform.ensure_broadcast.assert_called_once()
        platform.delete_broadcast.assert_called_once_with("id-1")
        platform.start_broadcast.assert_not_called()
        platform.stop_broadcast.assert_not_called()

    def test_settles_into_preview_and_never_calls_transition(self):
        platform = mock.Mock()
        platform.name = "youtube"
        platform.ensure_broadcast.return_value = BroadcastInfo("youtube", "id-1", "admin", True)
        not_ready = mock.Mock(preview=False, live=False, finished=False, recording_url=None)
        ready = mock.Mock(preview=True, live=False, finished=False, recording_url=None)
        platform.get_broadcast.side_effect = [not_ready, ready]
        obs = mock.Mock()
        wait = mock.Mock(side_effect=RuntimeError("Таймаут ожидания; последнее состояние"))
        when = datetime.datetime.now() + datetime.timedelta(days=40)
        template = {"id": "sunday", "common": {"title": "T"}, "youtube": {},
                    "vk": {}, "rutube": {}}
        with mock.patch("streamplanner_check.time") as mtime:
            mtime.monotonic.side_effect = [0, 0, 100]
            mtime.sleep.return_value = None
            mtime.time.return_value = 0
            with self.assertRaisesRegex(RuntimeError, "Таймаут"):
                run_native_check({"youtube": platform}, template, when, obs, wait=wait)
        self.assertEqual(platform.get_broadcast.call_count, 2)
        platform.delete_broadcast.assert_called_once_with("id-1")
        platform.start_broadcast.assert_not_called()
        platform.stop_broadcast.assert_not_called()


class TestWaitFor(unittest.TestCase):
    def test_timeout_raises_with_last_state(self):
        with mock.patch("streamplanner_check.time") as mtime:
            mtime.monotonic.side_effect = [0, 10, 100]
            mtime.sleep.return_value = None
            read = mock.Mock(return_value="state-1")
            with self.assertRaisesRegex(RuntimeError, "state-1"):
                wait_for(read, lambda state: False, 50, 10)
            self.assertEqual(read.call_count, 1)


class TestCredentialsHelpers(unittest.TestCase):
    def test_youtube_credentials_from_cdn(self):
        from youtube_live import YouTubePlatform
        platform = YouTubePlatform(oauth=mock.Mock())
        platform._request = mock.Mock(return_value={
            "items": [{"id": "s", "cdn": {"ingestionInfo": {
                "ingestionAddress": "rtmp://a", "streamName": "k"}}}]})
        self.assertEqual(platform.stream_credentials("s"), ("rtmp://a", "k"))

    def test_vk_and_rutube_credentials(self):
        from vk_live import VKPlatform
        from rutube_live import RutubePlatform
        vk_client = mock.Mock()
        vk_client.get_stream.return_value = {"data": {"credentials": {}}}
        vk_client.stream_credentials.return_value = ("rtmp://v", "vk-key")
        vk = VKPlatform(client=vk_client)
        self.assertEqual(vk.credentials("channel/sl_1"), ("rtmp://v", "vk-key"))
        vk_client.get_stream.assert_called_once_with("channel", "sl_1")

        rt_client = mock.Mock()
        rt_client.get_stream.return_value = {"input_servers": {"primary": "rtmp://r"},
                                             "input_key_gen": "rt-key"}
        rt_client.stream_credentials.return_value = ("rtmp://r", "rt-key")
        rt = RutubePlatform(client=rt_client)
        self.assertEqual(rt.credentials("id-1"), ("rtmp://r", "rt-key"))
