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

import rutube_live  # noqa: E402
from rutube_live import RutubeLive, RutubePlatform  # noqa: E402


class TestRutubePlatform(unittest.TestCase):
    def _template(self):
        return {"common": {"title": "Служение {date}", "description": "D", "cover": ""},
                "rutube": {"category_id": 63}}

    def test_create_saves_stream_and_permkey(self):
        client = mock.Mock()
        client.create_stream.return_value = "rt-1"
        platform = RutubePlatform(client=client)
        info = platform.create_broadcast(
            self._template(), datetime.datetime(2026, 12, 20, 10, 0))
        self.assertEqual(info.broadcast_id, "rt-1")
        self.assertEqual(info.admin_url, "https://studio.rutube.ru/stream/rt-1")
        self.assertEqual(client.create_stream.call_args.args[0], "Служение 20.12.2026")
        client.enable_permanent_key.assert_called_once_with("rt-1")

    def test_cover_failure_does_not_block_card(self):
        with tempfile.TemporaryDirectory() as tmp:
            cover = os.path.join(tmp, "c.jpg")
            with open(cover, "wb") as fh:
                fh.write(b"img")
            tpl = self._template()
            tpl["common"]["cover"] = cover
            client = mock.Mock()
            client.create_stream.return_value = "rt-1"
            client.set_thumbnail.side_effect = RuntimeError("503")
            info = RutubePlatform(client=client).create_broadcast(
                tpl, datetime.datetime(2026, 12, 20, 10, 0))
            self.assertEqual(info.broadcast_id, "rt-1")
            self.assertEqual(client.set_thumbnail.call_count, 2)

    def test_set_thumbnail_forwards_files_to_http(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "sess.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"cookies": [{"name": "jwt", "value": "j"}]}, fh)
            http = mock.Mock()
            done = mock.Mock(status_code=200, ok=True, body=b'{"thumbnail_url": "https://pic/x.jpg"}')
            done.json.return_value = {"thumbnail_url": "https://pic/x.jpg"}
            http.request.return_value = done
            live = RutubeLive(session_path=path, http=http)
            live.set_thumbnail("rt-1", "cover.jpg")
            call = http.request.call_args
            self.assertEqual(call.args[0], "POST")
            self.assertIn("video/rt-1/thumbnail/", call.args[1])
            self.assertEqual(call.kwargs["files"],
                             {"file": ("cover.jpg", "cover.jpg", "image/jpeg")})

    def test_go_live_is_single_call(self):
        client = mock.Mock()
        RutubePlatform(client=client).go_live("rt-1")
        client.go_live.assert_called_once_with("rt-1")

    def test_go_live_is_single_post_without_get(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "sess.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"cookies": [{"name": "jwt", "value": "j"}]}, fh)
            http = mock.Mock()
            done = mock.Mock(status_code=200, ok=True, body=b"{}")
            done.json.return_value = {}
            http.request.return_value = done
            live = RutubeLive(session_path=path, http=http)
            live.go_live("rt-1")
            self.assertEqual(http.request.call_count, 1)
            self.assertEqual(http.request.call_args.kwargs["json_body"],
                             {"access_status": "public"})

    def test_create_disables_push_auto_start(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "sess.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"cookies": [{"name": "jwt", "value": "j"}]}, fh)
            http = mock.Mock()
            ok = mock.Mock(status_code=200, ok=True, body=b'{"video": "rt-1"}')
            ok.json.return_value = {"video": "rt-1"}
            done = mock.Mock(status_code=200, ok=True, body=b"{}")
            done.json.return_value = {}
            http.request.side_effect = [ok, done]
            live = RutubeLive(session_path=path, http=http)
            self.assertEqual(live.create_stream("T", datetime.datetime(2026, 12, 20, 10, 0), 63), "rt-1")
            put_body = http.request.call_args_list[1].kwargs["json_body"]
            self.assertFalse(put_body["push_auto_start"])


if __name__ == "__main__":
    unittest.main()
