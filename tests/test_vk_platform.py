# -*- coding: utf-8 -*-
import datetime
import os
import sys
import unittest
from unittest import mock

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
sys.path.insert(0, SCRIPTS)

from vk_live import VKPlatform  # noqa: E402


class TestVKPlatform(unittest.TestCase):
    def test_create_includes_announcement_preview_and_record(self):
        client = mock.Mock()
        client.upcoming_videos.return_value = []
        client.create_stream.return_value = ({"data": {
            "streamSlot": {"id": 1}, "video": {"vkVideoId": 456}}}, "channel")
        client.get_stream.return_value = {"data": {"streamSlot": {}}}
        platform = VKPlatform(client=client)
        template = {
            "common": {"title": "T", "description": "D", "access": "public"},
            "vk": {"group_id": 1, "category": "", "preview": True,
                   "wallpost": True, "notify": True, "record": True,
                   "native_fields": {"description_data": "exported"}},
        }
        info = platform.ensure_broadcast(template, datetime.datetime(2026, 11, 29, 10, 0), test=False)
        kwargs = client.create_stream.call_args.kwargs
        self.assertTrue(kwargs["preview"])
        self.assertTrue(kwargs["wallpost"])
        self.assertTrue(kwargs["notify"])
        self.assertTrue(kwargs["record"])
        self.assertEqual(kwargs["settings"]["description_data"], "exported")
        self.assertEqual(kwargs["permissions"], "public")
        self.assertEqual(info.broadcast_id, "channel/sl_1")

    def test_actual_slot_is_not_reused(self):
        client = mock.Mock()
        client.upcoming_videos.return_value = [{"id": 456}]
        client.live_info.return_value = ("sl_1", "channel")
        client.get_stream.return_value = {"data": {"streamSlot": {
            "plannedAt": datetime.datetime(2026, 11, 29, 10, 0).timestamp(),
            "isOnline": True,
        }}}
        platform = VKPlatform(client=client)
        with self.assertRaisesRegex(RuntimeError, "уже идёт"):
            platform.ensure_broadcast({"common": {"title": "T", "access": "public"},
                                       "vk": {"group_id": 1}},
                                      datetime.datetime(2026, 11, 29, 10, 0), test=False)


class TestLiveInfo(unittest.TestCase):
    def test_create_uses_one_time_key_for_native_schedule(self):
        import vk_live
        client = vk_live.VKLive.__new__(vk_live.VKLive)
        client.channel_id = mock.Mock(return_value="channel")
        client._request = mock.Mock(return_value={"data": {
            "streamSlot": {"id": 1}, "video": {"vkVideoId": 456}}})
        when = datetime.datetime(2026, 11, 29, 10, 0)
        client.create_stream(1, "T", when, preview=True, permissions="by_link")
        payload = client._request.call_args.kwargs["data"]
        self.assertEqual(payload["is_temporary"], "true")
        self.assertEqual(payload["planned_at"], str(int(when.timestamp())))
        self.assertEqual(payload["use_stream_preview_mode"], "true")
        self.assertEqual(payload["vk_description"], "")

    def test_thumbnail_uses_official_upload_and_live_cover_id(self):
        import vk_live
        client = vk_live.VKLive.__new__(vk_live.VKLive)
        client._official_token = mock.Mock(return_value="token")
        client._http = mock.Mock()
        upload_url = mock.Mock()
        upload_url.json.return_value = {"response": {"upload_url": "https://upload.example"}
        }
        uploaded = mock.Mock()
        uploaded.json.return_value = {"photo_id": 123, "photo_hash": "hash", "images": []}
        saved = mock.Mock()
        saved.json.return_value = {"response": {"success": True}}
        client._http.get.return_value = upload_url
        client._http.post.side_effect = [uploaded, saved]
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            cover = os.path.join(tmp, "cover.jpg")
            with open(cover, "wb") as handle:
                handle.write(b"image")
            self.assertEqual(client.set_thumbnail(1, 456, cover), 123)
        upload_call = client._http.post.call_args_list[0]
        self.assertEqual(upload_call.args[0], "https://upload.example")
        self.assertIn("file", upload_call.kwargs["files"])
        save_call = client._http.post.call_args_list[1]
        self.assertEqual(save_call.kwargs["data"]["video_id"], 456)
        self.assertEqual(save_call.kwargs["data"]["owner_id"], -1)
        self.assertEqual(save_call.kwargs["data"]["set_thumb"], 1)
        self.assertIn('"photo_id": 123', save_call.kwargs["data"]["thumb_json"])

    def test_create_passes_description_and_cover(self):
        import tempfile
        client = mock.Mock()
        client.upcoming_videos.return_value = []
        client.create_stream.return_value = ({"data": {
            "streamSlot": {"id": 1}, "video": {"vkVideoId": 456}}}, "channel")
        client.set_thumbnail.return_value = 123
        # до загрузки обложки у видео её нет — после появляется; слот без cover
        client.video_get.side_effect = [{"image": []}, {"image": [{"url": "x"}]},
                                        {"image": [{"url": "x"}]}]
        client.get_stream.return_value = {"data": {"streamSlot": {}}}
        platform = VKPlatform(client=client)
        with tempfile.TemporaryDirectory() as tmp:
            cover = os.path.join(tmp, "cover.jpg")
            with open(cover, "wb") as handle:
                handle.write(b"image")
            template = {
                "common": {"title": "T", "description": "D", "cover": cover,
                           "access": "public"},
                "vk": {"group_id": 1, "preview": True, "native_fields": {}},
            }
            platform.ensure_broadcast(template, datetime.datetime(2026, 11, 29, 10, 0), test=False)
            self.assertEqual(client.create_stream.call_args.kwargs["description"], "D")
            # видео-обложка загружена (гарантия: без неё — ошибка)
            self.assertEqual(client.set_thumbnail.call_args_list[0],
                             mock.call(1, 456, cover))
            # привязка к слоту предпринята
            client.update_stream.assert_called_once_with(
                "channel", "sl_1", cover_image_id=123)

    def test_live_info_uses_permanent_video_get(self):
        import vk_live
        client = vk_live.VKLive.__new__(vk_live.VKLive)
        client.video_get = mock.Mock(return_value={
            "vk_live_slot_url": "sl_9", "vk_live_channel_name": "channel1"})
        self.assertEqual(client.live_info(-226905947, 456), ("sl_9", "channel1"))
        client.video_get.assert_called_once_with(226905947, 456)

    def test_live_token_expiry_triggers_reoauth(self):
        import vk_live
        client = vk_live.VKLive.__new__(vk_live.VKLive)
        client._live_token = "old"
        client._live_token_expires = 0  # срок неизвестен (старая сессия)
        client._http = mock.Mock()
        response = mock.Mock(status_code=200, content=b"{}")
        response.json.return_value = {"ok": True}
        client._http.request.return_value = response
        client._request("GET", "/x")
        client._http.request.assert_called_once()  # без попытки обмена

    def test_existing_card_missing_cover_gets_it(self):
        import tempfile
        client = mock.Mock()
        client.upcoming_videos.return_value = [{"id": 456}]
        client.live_info.return_value = ("sl_7", "channel")
        when = datetime.datetime.now() + datetime.timedelta(hours=2)
        client.get_stream.return_value = {
            "data": {"streamSlot": {"plannedAt": int(when.timestamp())}}}
        client.video_get.side_effect = [{"image": []}, {"image": [{"url": "x"}]},
                                        {"image": [{"url": "x"}]}]
        client.set_thumbnail.return_value = 123
        platform = VKPlatform(client=client)
        with tempfile.TemporaryDirectory() as tmp:
            cover = os.path.join(tmp, "cover.jpg")
            with open(cover, "wb") as handle:
                handle.write(b"image")
            template = {
                "common": {"title": "T", "cover": cover},
                "vk": {"group_id": 1, "native_fields": {}},
            }
            info = platform.ensure_broadcast(template, when, test=False)
            self.assertFalse(info.created)
            client.set_thumbnail.assert_called()
            client.update_stream.assert_called_once_with(
                "channel", "sl_7", cover_image_id=123)
