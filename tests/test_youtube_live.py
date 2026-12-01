# -*- coding: utf-8 -*-
import datetime
import os
import sys
import unittest
from unittest import mock

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
sys.path.insert(0, SCRIPTS)

from youtube_live import YouTubePlatform  # noqa: E402


class TestYouTubePlatform(unittest.TestCase):
    def setUp(self):
        self.platform = YouTubePlatform(oauth=mock.Mock())
        self.platform.oauth.access_token.return_value = "token"
        self.template = {
            "id": "sunday",
            "common": {"title": "Служение", "description": "D", "cover": "",
                       "access": "public"},
            "youtube": {"stream_id": "stream-1", "category_id": "29",
                        "tags": ["церковь"], "auto_start": True, "auto_stop": True,
                        "monitor_stream": True, "record_from_start": True,
                        "enable_dvr": True, "enable_embed": True,
                        "projection": "rectangular", "self_declared_made_for_kids": False},
        }

    def test_create_bind_and_verify(self):
        when = datetime.datetime(2026, 11, 29, 10, 0)
        self.platform._request = mock.Mock(side_effect=[
            {"items": []},
            {"id": "video-1"},
            {},
            {"items": [{"id": "video-1", "snippet": {"scheduledStartTime": "2026-11-29T07:00:00Z"},
                        "status": {"privacyStatus": "public"},
                        "contentDetails": {"boundStreamId": "stream-1"}}]},
        ])
        self.platform._update_video_metadata = mock.Mock()
        info = self.platform.ensure_broadcast(self.template, when, test=False)
        self.assertEqual(info.broadcast_id, "video-1")
        insert = self.platform._request.call_args_list[1]
        body = insert.kwargs["json_body"]
        self.assertEqual(body["snippet"]["scheduledStartTime"], "2026-11-29T07:00:00Z")
        self.assertTrue(body["contentDetails"]["enableAutoStart"])
        self.assertTrue(body["contentDetails"]["enableAutoStop"])
        bind = self.platform._request.call_args_list[2]
        self.assertEqual(bind.kwargs["params"]["streamId"], "stream-1")

    def test_cover_upload_retries_and_succeeds(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            cover = os.path.join(tmp, "cover.jpg")
            with open(cover, "wb") as handle:
                handle.write(b"image")
            self.template["common"]["cover"] = cover
            self.platform._request = mock.Mock(side_effect=[
                {"items": []}, {"id": "video-1"}, {},
                {"items": [{"id": "video-1", "snippet": {
                    "scheduledStartTime": "2026-11-29T07:00:00Z"},
                    "status": {"privacyStatus": "public"},
                    "contentDetails": {"boundStreamId": "stream-1"}}]},
            ])
            self.platform._update_video_metadata = mock.Mock()
            with mock.patch("youtube_live._upload_thumbnail", side_effect=[
                    RuntimeError("403"), RuntimeError("403"), None]) as upload:
                info = self.platform.ensure_broadcast(
                    self.template, datetime.datetime(2026, 11, 29, 10, 0), test=False)
            self.assertEqual(info.broadcast_id, "video-1")
            self.assertEqual(upload.call_count, 3)

    def test_cover_upload_failure_is_reported(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            cover = os.path.join(tmp, "cover.jpg")
            with open(cover, "wb") as handle:
                handle.write(b"image")
            self.template["common"]["cover"] = cover
            self.platform._request = mock.Mock(side_effect=[
                {"items": []}, {"id": "video-1"}, {},
                {"items": [{"id": "video-1", "snippet": {
                    "scheduledStartTime": "2026-11-29T07:00:00Z"},
                    "status": {"privacyStatus": "public"},
                    "contentDetails": {"boundStreamId": "stream-1"}}]},
            ])
            self.platform._update_video_metadata = mock.Mock()
            with mock.patch("youtube_live._upload_thumbnail",
                            side_effect=RuntimeError("403")) as upload:
                with self.assertRaises(RuntimeError):
                    self.platform.ensure_broadcast(
                        self.template, datetime.datetime(2026, 11, 29, 10, 0), test=False)
            self.assertEqual(upload.call_count, 3)

    def test_test_card_is_unlisted(self):
        self.assertEqual(self.platform._privacy(self.template, True), "unlisted")

    def test_live_is_read_not_triggered(self):
        self.platform._request = mock.Mock(side_effect=[
            {"items": [{"id": "v", "snippet": {"scheduledStartTime": "2026-11-29T07:00:00Z"},
                        "status": {"lifeCycleStatus": "live"},
                        "contentDetails": {"boundStreamId": "s",
                                           "monitorStream": {"enableMonitorStream": True}}}]},
            {"items": [{"status": {"streamStatus": "active"}}]},
            {"items": [{"status": {"uploadStatus": "processed"}}]},
        ])
        state = self.platform.get_broadcast("v")
        self.assertTrue(state.live)
        for call in self.platform._request.call_args_list:
            self.assertNotIn("transition", call.args[1])


class TestYouTubeGoLive(unittest.TestCase):
    def setUp(self):
        self.platform = YouTubePlatform(oauth=mock.Mock())
        self.platform.oauth.access_token.return_value = "token"

    def _broadcast(self, lifecycle, stream_id="stream-1"):
        return {"items": [{"id": "v1",
                           "status": {"lifeCycleStatus": lifecycle},
                           "contentDetails": {"boundStreamId": stream_id}}]}

    def test_already_live(self):
        self.platform._request = mock.Mock(return_value=self._broadcast("live"))
        self.assertEqual(self.platform.go_live("v1"), "уже в эфире")
        for call in self.platform._request.call_args_list:
            self.assertNotIn("transition", call.args[1])

    def test_transition_when_stream_active(self):
        self.platform._request = mock.Mock(side_effect=[
            self._broadcast("testing"),
            {"items": [{"status": {"streamStatus": "active"}}]},
            {},
            self._broadcast("liveStarting"),
        ])
        self.assertEqual(self.platform.go_live("v1"), "в эфире")
        transition = self.platform._request.call_args_list[2]
        self.assertIn("transition", transition.args[1])
        self.assertEqual(transition.kwargs["params"]["broadcastStatus"], "live")

    def test_inactive_stream_has_clear_message(self):
        self.platform._request = mock.Mock(side_effect=[
            self._broadcast("ready"),
            {"items": [{"status": {"streamStatus": "inactive"}}]},
        ])
        with self.assertRaises(RuntimeError) as ctx:
            self.platform.go_live("v1")
        self.assertIn("OBS", str(ctx.exception))

    def test_bad_lifecycle_suggests_recreate(self):
        self.platform._request = mock.Mock(return_value=self._broadcast("complete"))
        with self.assertRaises(RuntimeError) as ctx:
            self.platform.go_live("v1")
        self.assertIn("заново", str(ctx.exception))

    def test_missing_stream_binding_suggests_recreate(self):
        self.platform._request = mock.Mock(return_value=self._broadcast("ready", stream_id=None))
        with self.assertRaises(RuntimeError) as ctx:
            self.platform.go_live("v1")
        self.assertIn("заново", str(ctx.exception))

    def test_enable_auto_start_read_modify_write(self):
        platform = YouTubePlatform(oauth=mock.Mock())
        platform._request = mock.Mock(side_effect=[
            {"items": [{"id": "v1", "contentDetails": {
                "boundStreamId": "s1", "enableAutoStart": False,
                "enableAutoStop": True, "monitorStream": {"enableMonitorStream": True}}}]},
            {},
        ])
        platform.enable_auto_start("v1")
        put = platform._request.call_args_list[1]
        self.assertEqual(put.args[0], "PUT")
        details = put.kwargs["json_body"]["contentDetails"]
        self.assertTrue(details["enableAutoStart"])
        self.assertTrue(details["enableAutoStop"])
        self.assertEqual(details["boundStreamId"], "s1")

    def test_ready_goes_through_testing_first(self):
        platform = YouTubePlatform(oauth=mock.Mock())
        platform.oauth.access_token.return_value = "token"
        calls = []

        def fake_request(method, path, **kwargs):
            calls.append(path)
            if path == "liveBroadcasts" and method == "GET":
                lifecycle = "ready" if calls.count("liveBroadcasts") == 1 else "testing"
                if calls.count("liveBroadcasts") >= 4:
                    lifecycle = "live"
                return {"items": [{"id": "v1",
                                   "status": {"lifeCycleStatus": lifecycle},
                                   "contentDetails": {"boundStreamId": "s1"}}]}
            if path == "liveStreams":
                return {"items": [{"status": {"streamStatus": "active"}}]}
            if "transition" in path:
                return {}
            raise AssertionError(path)

        platform._request = fake_request
        self.assertEqual(platform.go_live("v1"), "в эфире")
        transitions = [p for p in calls if "transition" in p]
        self.assertEqual(len(transitions), 2)
