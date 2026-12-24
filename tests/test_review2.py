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

import http_api  # noqa: E402
import rutube_live  # noqa: E402
import streamplanner_golive as golive  # noqa: E402
import streamplanner_setup as setup  # noqa: E402
import vk_live  # noqa: E402
from streamplanner_core import friendly_error  # noqa: E402
from youtube_live import YouTubePlatform  # noqa: E402


class TestReview2(unittest.TestCase):
    def test_load_existing_event_rejects_corrupt_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "state.json")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("{bad")
            with self.assertRaises(RuntimeError):
                setup.load_existing_event(path, "sunday", datetime.datetime(2026, 12, 27, 10, 0))

    def test_youtube_go_live_uses_transition_response_without_extra_get(self):
        yt = YouTubePlatform(oauth=mock.Mock(), http=mock.Mock())
        yt._request = mock.Mock(side_effect=[
            {"items": [{"id": "v", "status": {"lifeCycleStatus": "ready"}}]},
            {"id": "v", "status": {"lifeCycleStatus": "testing"}},
            {"id": "v", "status": {"lifeCycleStatus": "live"}},
        ])
        with mock.patch("youtube_live.time.sleep") as sleep:
            yt.go_live("v")
        sleep.assert_not_called()
        self.assertEqual(yt._request.call_count, 3)

    def test_youtube_go_live_waits_only_if_still_ready(self):
        yt = YouTubePlatform(oauth=mock.Mock(), http=mock.Mock())
        yt._request = mock.Mock(side_effect=[
            {"items": [{"id": "v", "status": {"lifeCycleStatus": "ready"}}]},
            {"id": "v", "status": {"lifeCycleStatus": "ready"}},
            {"items": [{"id": "v", "status": {"lifeCycleStatus": "testing"}}]},
            {"id": "v", "status": {"lifeCycleStatus": "live"}},
        ])
        with mock.patch("youtube_live.time.sleep") as sleep:
            yt.go_live("v")
        sleep.assert_called_once()
        self.assertEqual(yt._request.call_count, 4)

    def test_youtube_credentials_remember_created_stream_id(self):
        yt = YouTubePlatform(oauth=mock.Mock(), http=mock.Mock())
        yt.oauth.access_token.return_value = "tok"
        yt._request = mock.Mock(side_effect=[
            {"id": "v"}, {}, {"items": [{"cdn": {"ingestionInfo": {"ingestionAddress": "srv", "streamName": "key"}}}] }])
        tpl = {"common": {"title": "T"}, "youtube": {"stream_id": "custom-stream"}}
        yt.create_broadcast(tpl, datetime.datetime(2026, 12, 27, 10, 0))
        self.assertEqual(yt.credentials("v"), ("srv", "key"))
        self.assertEqual(yt._request.call_args_list[2].kwargs["params"]["id"], "custom-stream")

    def test_friendly_error_wrong_account(self):
        self.assertIn("аккаунт", friendly_error("youtube", "YouTube OAuth: авторизован не тот аккаунт Google"))

    def test_permkey_single_refresh_attempt(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "rt.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"cookies": [{"name": "jwt", "value": "j"}]}, fh)
            http = mock.Mock()
            http.request.return_value = mock.Mock(status_code=401, ok=False)
            live = rutube_live.RutubeLive(session_path=path, http=http)
            live._refresh = mock.Mock(return_value=True)
            with self.assertRaises(rutube_live.SessionExpired):
                live.enable_permanent_key("rt-1")
            self.assertEqual(http.request.call_count, 2)

    def test_http_3xx_is_not_ok(self):
        self.assertFalse(http_api.HttpResponse(302, [], b"").ok)

    def test_vk_renew_uses_http_cookies_without_browser_and_instance_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "vk.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"web_token": "w", "cookies": {"remixsid": "sid"}, "device_id": "dev"}, fh)
            live = vk_live.VKLive(session_path=path, http=mock.Mock())
            r1 = mock.Mock(status_code=200, cookies={})
            r1.json.return_value = [{"access_token": "fresh-web", "expires": 9999999999}]
            r2 = mock.Mock(status_code=200, cookies={})
            r2.json.return_value = {"access_token": "fresh-live", "expires_in": 2592000}
            live._http.request.side_effect = [r1, r2]
            with mock.patch.object(vk_live, "capture_tokens", side_effect=RuntimeError("no browser")) as cap:
                self.assertTrue(live._renew_session())
            cap.assert_not_called()
            with open(path, encoding="utf-8") as fh:
                saved = json.load(fh)
            self.assertEqual(saved["web_token"], "fresh-web")
            self.assertEqual(saved["live_token"], "fresh-live")

    def test_golive_main_self_deletes_on_success(self):
        with mock.patch.object(golive, "run_golive", return_value=True), \
                mock.patch.object(golive.subprocess, "run") as run:
            rc = golive.main_args(["--when", "2026-12-27 10:00", "--task-name", "SP-Test"])
        self.assertEqual(rc, 0)
        self.assertEqual(run.call_args.args[0][:2], ["schtasks", "/Delete"])


if __name__ == "__main__":
    unittest.main()
