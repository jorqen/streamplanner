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

import vk_live  # noqa: E402
from vk_live import VKLive, VKPlatform  # noqa: E402


class TestVKPlatform(unittest.TestCase):
    def _template(self):
        return {"common": {"title": "Служение {date}", "description": "D", "cover": ""},
                "vk": {"group_id": 226905947}}

    def test_create_temporary_slot_with_date_title_and_full_span(self):
        client = mock.Mock()
        client.create_stream.return_value = (
            "sl_9", "channel34480869", 456, ("rtmp://vsu.mycdn.me/input/", "k1"))
        info = VKPlatform(client=client).create_broadcast(
            self._template(), datetime.datetime(2026, 12, 20, 10, 0))
        self.assertEqual(info.broadcast_id, "channel34480869/sl_9")
        self.assertEqual(info.admin_url,
                         "https://cabinet.vkvideo.ru/dashboard/?section=video_video_analytics&vid=456")
        self.assertEqual(client.create_stream.call_args.args[1], "Служение 20.12.2026")
        span = json.loads(json.loads(vk_live._title_data("Служение 20.12.2026"))[0]["content"])
        self.assertEqual(span[2], [[None, len("Служение 20.12.2026"), 0]])

    def test_credentials_reuse_creation_response_without_get(self):
        client = mock.Mock()
        client.create_stream.return_value = (
            "sl_9", "channel34480869", 456, ("rtmp://vsu.mycdn.me/input/", "k1"))
        platform = VKPlatform(client=client)
        platform.create_broadcast(self._template(), datetime.datetime(2026, 12, 20, 10, 0))
        self.assertEqual(platform.credentials("channel34480869/sl_9"),
                         ("rtmp://vsu.mycdn.me/input/", "k1"))
        client.get_stream.assert_not_called()

    def test_cover_failure_does_not_block_card(self):
        with tempfile.TemporaryDirectory() as tmp:
            cover = os.path.join(tmp, "c.jpg")
            with open(cover, "wb") as fh:
                fh.write(b"img")
            tpl = self._template()
            tpl["common"]["cover"] = cover
            client = mock.Mock()
            client.create_stream.return_value = (
                "sl_1", "channel", 1, ("rtmp://vsu.mycdn.me/input/", "k1"))
            client.set_thumbnail.side_effect = RuntimeError("API quota exceeded")
            info = VKPlatform(client=client).create_broadcast(
                tpl, datetime.datetime(2026, 12, 20, 10, 0))
            self.assertEqual(info.broadcast_id, "channel/sl_1")
            self.assertEqual(client.set_thumbnail.call_count, 2)

    def test_go_live_is_single_call(self):
        client = mock.Mock()
        VKPlatform(client=client).go_live("channel/sl_9")
        client.go_live.assert_called_once_with("channel", "sl_9")


class TestVKLiveTransport(unittest.TestCase):
    def _session(self, tmp):
        path = os.path.join(tmp, "vk-session.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"web_token": "web", "live_token": "live",
                       "live_token_expires": 4102444800}, fh)
        return path

    def test_go_live_is_single_put_without_get(self):
        with tempfile.TemporaryDirectory() as tmp:
            http = mock.Mock()
            done = mock.Mock(status_code=200, ok=True, body=b"{}")
            done.json.return_value = {}
            http.request.return_value = done
            live = VKLive(session_path=self._session(tmp), http=http)
            live.go_live("channel34480869", "sl_9")
            self.assertEqual(http.request.call_count, 1)
            self.assertEqual(http.request.call_args.args[0], "PUT")

    def test_401_reexchanges_token_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            http = mock.Mock()
            denied = mock.Mock(status_code=401, ok=False, text="denied")
            exchanged = mock.Mock(status_code=200, ok=True, body=b'{"access_token": "live2"}')
            exchanged.json.return_value = {"access_token": "live2"}
            done = mock.Mock(status_code=200, ok=True, body=b"{}")
            done.json.return_value = {}
            http.request.side_effect = [denied, exchanged, done]
            live = VKLive(session_path=self._session(tmp), http=http)
            live._request("GET", "/v1/test")
            self.assertEqual(http.request.call_count, 3)

    def test_uses_vk_api_library_for_thumbnail(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._session(tmp)
            with open(os.path.join(tmp, "vk-api-token.json"), "w", encoding="utf-8") as fh:
                json.dump({"token": "official"}, fh)
            with mock.patch.object(vk_live.vk_api, "VkApi") as api_cls, \
                    mock.patch.object(vk_live.vk_api, "VkUpload") as upload_cls:
                VKLive(session_path=path).set_thumbnail(226905947, 456, "cover.jpg")
            upload_cls.return_value.thumb_video.assert_called_once_with(
                "cover.jpg", owner_id=-226905947, video_id=456)

    def test_thumbnail_prefers_http_video_token_without_browser(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "vk-session.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"cookies": {"remixsid": "sid"}, "device_id": "d"}, fh)
            http = mock.Mock()
            r = mock.Mock(status_code=200, cookies={})
            r.json.return_value = [{"access_token": "video-tok-http", "expires": 4102444800}]
            http.request.return_value = r
            with mock.patch.object(vk_live.vk_api, "VkApi") as api_cls, \
                    mock.patch.object(vk_live.vk_api, "VkUpload") as upload_cls:
                VKLive(session_path=path, http=http).set_thumbnail(226905947, 456, "cover.jpg")
            self.assertEqual(api_cls.call_args.kwargs["token"], "video-tok-http")
            upload_cls.return_value.thumb_video.assert_called_once_with(
                "cover.jpg", owner_id=-226905947, video_id=456)

    def test_thumbnail_uses_timeout_sessions(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._session(tmp)
            with open(os.path.join(tmp, "vk-api-token.json"), "w", encoding="utf-8") as fh:
                json.dump({"token": "official"}, fh)
            created_sessions = []

            class FakeSession:
                def __init__(self):
                    self.closed = False
                    created_sessions.append(self)

                def close(self):
                    self.closed = True

            with mock.patch.object(vk_live, "_TimeoutSession", side_effect=FakeSession), \
                    mock.patch.object(vk_live.vk_api, "VkApi") as api_cls, \
                    mock.patch.object(vk_live.vk_api, "VkUpload") as upload_cls:
                VKLive(session_path=path).set_thumbnail(226905947, 456, "cover.jpg")
            self.assertEqual(len(created_sessions), 2)
            self.assertIs(api_cls.call_args.kwargs["session"], created_sessions[0])
            self.assertIs(upload_cls.return_value.http, created_sessions[1])
            self.assertTrue(all(s.closed for s in created_sessions))

    def test_timeout_session_sets_default_timeout(self):
        sess = vk_live._TimeoutSession()
        try:
            with mock.patch("requests.sessions.Session.request") as req:
                sess.request("POST", "https://example.com")
            self.assertEqual(req.call_args.kwargs["timeout"], vk_live.VK_THUMB_TIMEOUT)
        finally:
            sess.close()


if __name__ == "__main__":
    unittest.main()
