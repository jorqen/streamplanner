# -*- coding: utf-8 -*-
import datetime
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
sys.path.insert(0, SCRIPTS)

import http_api  # noqa: E402
import rutube_live  # noqa: E402
import streamplanner_setup as setup  # noqa: E402
import vk_live  # noqa: E402
from streamplanner_core import BroadcastInfo  # noqa: E402
from youtube_live import YouTubePlatform  # noqa: E402


class TestRawUploadAndLazySessions(unittest.TestCase):
    def test_raw_path_upload_uses_data_binary_without_multipart(self):
        with tempfile.NamedTemporaryFile(suffix=".jpg") as img:
            img.write(b"\xff\xd8jpeg")
            img.flush()
            calls = []

            def fake_run(args, **kwargs):
                out_path = args[args.index("-o") + 1]
                hdr_path = args[args.index("-D") + 1]
                with open(out_path, "wb") as fh: fh.write(b"{}")
                open(hdr_path, "wb").write(b"HTTP/1.1 200 OK\r\n\r\n")
                calls.append(args)
                return subprocess.CompletedProcess(args, 0, stdout=b"200", stderr=b"")

            with mock.patch.object(http_api.subprocess, "run", fake_run):
                http_api.request("POST", "https://example.test/upload",
                                 raw_path=img.name, headers={"Content-Type": "image/jpeg"})
            args = calls[0]
            self.assertEqual(args[args.index("--data-binary") + 1], "@" + img.name)
            self.assertNotIn("-F", args)
            self.assertIn("Content-Type: image/jpeg", args)

    def test_missing_session_does_not_block_other_platforms(self):
        with tempfile.TemporaryDirectory() as tmp:
            vk = vk_live.VKPlatform(client=vk_live.VKLive(
                session_path=os.path.join(tmp, "missing-vk.json"), http=mock.Mock()))
            rt = rutube_live.RutubePlatform(client=rutube_live.RutubeLive(
                session_path=os.path.join(tmp, "missing-rt.json"), http=mock.Mock()))
            platforms = {"youtube": mock.Mock(), "vk": vk, "rutube": rt}
            platforms["youtube"].create_broadcast.return_value = BroadcastInfo(
                "youtube", "yt-1", "admin", True)
            results, errors = __import__("streamplanner_core").create_broadcasts(
                platforms, {"id": "sunday"}, datetime.datetime(2026, 12, 27, 10, 0))
            self.assertEqual(set(results), {"youtube"})
            self.assertEqual(set(errors), {"vk", "rutube"})

    def test_youtube_cover_uses_raw_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            cover = os.path.join(tmp, "c.jpg")
            with open(cover, "wb") as fh: fh.write(b"img")
            yt = YouTubePlatform(oauth=mock.Mock(), http=mock.Mock())
            yt.oauth.access_token.return_value = "tok"
            yt._request = mock.Mock(side_effect=[{"id": "v1"}, {}])
            yt._http.request.return_value = mock.Mock(ok=True)
            tpl = {"common": {"title": "T {date}", "cover": cover}, "youtube": {"stream_id": "s"}}
            yt.create_broadcast(tpl, datetime.datetime(2026, 12, 27, 10, 0))
            kwargs = yt._http.request.call_args.kwargs
            self.assertEqual(kwargs["raw_path"], cover)
            self.assertNotIn("files", kwargs)
            self.assertEqual(kwargs["headers"]["Content-Type"], "image/jpeg")


class TestRutubeCookiesAndState(unittest.TestCase):
    def test_prefers_studio_csrf_token_and_preserves_domains(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "rt.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"cookies": [
                    {"name": "csrftoken", "value": "studio-csrf", "domain": "studio.rutube.ru", "path": "/"},
                    {"name": "csrftoken", "value": "root-csrf", "domain": ".rutube.ru", "path": "/"},
                    {"name": "jwt", "value": "j", "domain": ".rutube.ru", "path": "/"},
                ]}, fh)
            live = rutube_live.RutubeLive(session_path=path, http=mock.Mock())
            self.assertEqual(live._headers(write=True)["X-CSRFToken"], "studio-csrf")
            live._save()
            with open(path, encoding="utf-8") as fh:
                saved = json.load(fh)
            domains = {c["name"] + "@" + c["domain"] for c in saved["cookies"]}
            self.assertIn("csrftoken@studio.rutube.ru", domains)

    def test_permkey_failure_does_not_lose_created_card(self):
        with tempfile.TemporaryDirectory() as tmp:
            cover = os.path.join(tmp, "c.jpg")
            with open(cover, "wb") as fh: fh.write(b"img")
            client = mock.Mock()
            client.create_stream.return_value = "rt-9"
            client.enable_permanent_key.side_effect = RuntimeError("permkey 400")
            tpl = {"common": {"title": "T", "cover": ""}, "rutube": {"category_id": 63}}
            info = rutube_live.RutubePlatform(client=client).create_broadcast(
                tpl, datetime.datetime(2026, 12, 27, 10, 0))
            self.assertEqual(info.broadcast_id, "rt-9")

    def test_save_event_atomic_and_refuses_corrupt_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "state.json")
            when = datetime.datetime(2026, 12, 27, 10, 0)
            setup.save_event(path, "sunday", when, {"vk": BroadcastInfo("vk", "sl", "url", True)})
            self.assertFalse(os.path.exists(path + ".tmp"))
            with open(path, "w", encoding="utf-8") as fh: fh.write("{corrupt")
            with self.assertRaises(RuntimeError):
                setup.save_event(path, "sunday", when, {"youtube": BroadcastInfo("youtube", "yt", "u", True)})
            with open(path, encoding="utf-8") as fh:
                self.assertEqual(fh.read(), "{corrupt")

    def test_task_xml_allows_battery_execution(self):
        xml = setup.build_golive_task_xml(datetime.datetime(2026, 12, 27, 10, 0), "t")
        self.assertIn("<DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>", xml)
        self.assertIn("<StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>", xml)

    def test_stale_last_template_falls_back_to_first(self):
        from streamplanner_app import initial_values
        config = {"templates": [{"id": "sunday", "name": "Вс", "common": {"start_time": "10:00"}}]}
        values = initial_values(config, {"last_template": "removed-template"})
        self.assertEqual(values["template_id"], "sunday")


if __name__ == "__main__":
    unittest.main()
