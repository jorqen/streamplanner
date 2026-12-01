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

import streamplanner_golive  # noqa: E402


class TestLoadEvent(unittest.TestCase):
    def _patch_state(self, tmp, state):
        path = os.path.join(tmp, "app-state.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(state, fh)
        return mock.patch.object(streamplanner_golive, "STATE_PATH", path)

    def test_returns_broadcast_ids_for_matching_time(self):
        when = datetime.datetime(2026, 11, 29, 10, 0)
        state = {"events": [{
            "template_id": "sunday", "when": when.isoformat(),
            "platforms": {
                "youtube": {"broadcast_id": "yt-1"},
                "vk": {"broadcast_id": "channel/sl_1"},
                "rutube": {"broadcast_id": "rt-1"},
            },
        }]}
        with tempfile.TemporaryDirectory() as tmp:
            with self._patch_state(tmp, state):
                event = streamplanner_golive.load_event(when)
        self.assertEqual(event, {"youtube": "yt-1", "vk": "channel/sl_1",
                                 "rutube": "rt-1"})

    def test_other_time_returns_none(self):
        when = datetime.datetime(2026, 11, 29, 10, 0)
        state = {"events": [{"template_id": "sunday", "when": when.isoformat(),
                             "platforms": {"youtube": {"broadcast_id": "yt-1"}}}]}
        with tempfile.TemporaryDirectory() as tmp:
            with self._patch_state(tmp, state):
                other = when + datetime.timedelta(hours=2)
                self.assertIsNone(streamplanner_golive.load_event(other))

    def test_missing_state_returns_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(streamplanner_golive, "STATE_PATH",
                                   os.path.join(tmp, "none.json")):
                self.assertIsNone(streamplanner_golive.load_event(
                    datetime.datetime(2026, 11, 29, 10, 0)))


class _FakeVKClient:
    """states — очередь ответов get_stream (dict streamSlot)."""

    def __init__(self, states):
        self._states = list(states)
        self.go_live_calls = 0
        self.updates = []

    def get_stream(self, channel, slot):
        state = self._states.pop(0) if len(self._states) > 1 else self._states[0]
        return {"data": {"streamSlot": state}}

    def go_live(self, channel, slot):
        self.go_live_calls += 1

    def update_stream(self, channel, slot, **kwargs):
        self.updates.append(kwargs)


class TestBringVkLive(unittest.TestCase):
    def test_already_live(self):
        client = _FakeVKClient([{"isOnline": True, "isInPreviewMode": False}])
        state, detail = streamplanner_golive.bring_vk_live(client, "ch", "sl")
        self.assertEqual(state, streamplanner_golive.LIVE)
        self.assertEqual(client.go_live_calls, 0)

    def test_preview_removed_via_api(self):
        client = _FakeVKClient([
            {"isOnline": True, "isInPreviewMode": True},
            {"isOnline": True, "isInPreviewMode": False},
        ])
        state, detail = streamplanner_golive.bring_vk_live(client, "ch", "sl")
        self.assertEqual(state, streamplanner_golive.LIVE)
        self.assertEqual(client.go_live_calls, 1)

    def test_no_stream_arms_auto_start(self):
        client = _FakeVKClient([{"isOnline": False, "isInPreviewMode": False}])
        state, detail = streamplanner_golive.bring_vk_live(client, "ch", "sl")
        self.assertEqual(state, streamplanner_golive.ARMED)
        self.assertEqual(client.updates, [{"preview": False}])
        self.assertIn("автостарт", detail)


class _FakeRutube:
    def __init__(self, states):
        self._states = list(states)
        self.start_calls = 0

    def get_stream(self, rid):
        return self._states.pop(0) if len(self._states) > 1 else self._states[0]

    def start_stream(self, rid):
        self.start_calls += 1
        return {}


class TestBringRutubeLive(unittest.TestCase):
    def test_already_live(self):
        rc = _FakeRutube([{"stream_status": "actual", "access_status": "public"}])
        state, _ = streamplanner_golive.bring_rutube_live(rc, "id")
        self.assertEqual(state, streamplanner_golive.LIVE)
        self.assertEqual(rc.start_calls, 0)

    def test_public_enabled_via_api(self):
        rc = _FakeRutube([
            {"stream_status": "actual", "access_status": "private"},
            {"stream_status": "actual", "access_status": "public"},
        ])
        state, _ = streamplanner_golive.bring_rutube_live(rc, "id")
        self.assertEqual(state, streamplanner_golive.LIVE)
        self.assertEqual(rc.start_calls, 1)

    def test_no_stream_reports_native_autostart(self):
        rc = _FakeRutube([{"stream_status": "wait"}])
        state, detail = streamplanner_golive.bring_rutube_live(rc, "id")
        self.assertEqual(state, streamplanner_golive.ARMED)
        self.assertIn("автостарт", detail)


class _FakeYouTube:
    def __init__(self, lifecycle, stream_status="inactive", enable_ok=True):
        self.lifecycle = lifecycle
        self.stream_status = stream_status
        self.enable_auto_start_calls = 0
        self.enable_ok = enable_ok

    def _request(self, method, path, **kwargs):
        if path == "liveBroadcasts" and method == "GET":
            return {"items": [{
                "id": "v1", "status": {"lifeCycleStatus": self.lifecycle},
                "contentDetails": {"boundStreamId": "s1",
                                   "enableAutoStart": False}}]}
        if path == "liveStreams":
            return {"items": [{"status": {"streamStatus": self.stream_status}}]}
        raise AssertionError("unexpected " + path)

    def go_live(self, bid):
        self.lifecycle = "live"

    def enable_auto_start(self, bid):
        if not self.enable_ok:
            raise RuntimeError("update rejected")
        self.enable_auto_start_calls += 1


class TestBringYouTubeLive(unittest.TestCase):
    def test_already_live(self):
        yt = _FakeYouTube("live")
        state, _ = streamplanner_golive.bring_youtube_live(yt, "v1")
        self.assertEqual(state, streamplanner_golive.LIVE)

    def test_transition_when_stream_active(self):
        yt = _FakeYouTube("testing", stream_status="active")
        state, detail = streamplanner_golive.bring_youtube_live(yt, "v1")
        self.assertEqual(state, streamplanner_golive.LIVE)
        self.assertIn("API", detail)

    def test_no_stream_arms_auto_start(self):
        yt = _FakeYouTube("ready", stream_status="inactive")
        state, detail = streamplanner_golive.bring_youtube_live(yt, "v1")
        self.assertEqual(state, streamplanner_golive.ARMED)
        self.assertEqual(yt.enable_auto_start_calls, 1)
        self.assertIn("автостарт", detail)

    def test_bad_lifecycle_is_failure(self):
        yt = _FakeYouTube("complete")
        state, detail = streamplanner_golive.bring_youtube_live(yt, "v1")
        self.assertEqual(state, streamplanner_golive.FAILED)
        self.assertIn("заново", detail)


class TestBringVkPermanent(unittest.TestCase):
    def test_no_broadcast_arms_nothing(self):
        with mock.patch.object(streamplanner_golive.vk_live,
                               "permanent_live_broadcast", return_value=None):
            state, detail = streamplanner_golive.bring_vk_permanent(
                226905947, "Title", "Desc", "")
        self.assertEqual(state, streamplanner_golive.ARMED)
        self.assertIn("автоматически", detail)

    def test_broadcast_gets_metadata(self):
        edits = []
        thumbs = []

        class _VK:
            def set_thumbnail(self, group_id, video_id, cover):
                thumbs.append((group_id, video_id, cover))

        with mock.patch.object(streamplanner_golive.vk_live,
                               "permanent_live_broadcast",
                               return_value={"id": "111", "title": "LIVE: старое"}), \
                mock.patch.object(streamplanner_golive.vk_live, "edit_broadcast",
                                  side_effect=lambda *a, **k: edits.append(k)), \
                mock.patch.object(streamplanner_golive.vk_live, "VKLive",
                                  return_value=_VK()), \
                mock.patch.object(streamplanner_golive.os.path, "exists",
                                  return_value=True):
            state, detail = streamplanner_golive.bring_vk_permanent(
                226905947, "Новое название", "Desc", "/cover.jpg")
        self.assertEqual(state, streamplanner_golive.LIVE)
        self.assertEqual(edits[0]["title"], "Новое название")
        self.assertEqual(thumbs, [(226905947, "111", "/cover.jpg")])

    def test_matching_title_skips_metadata(self):
        with mock.patch.object(streamplanner_golive.vk_live,
                               "permanent_live_broadcast",
                               return_value={"id": "111", "title": "Новое название"}), \
                mock.patch.object(streamplanner_golive.vk_live, "edit_broadcast") as edit:
            state, _ = streamplanner_golive.bring_vk_permanent(
                226905947, "Новое название", "Desc", "")
        self.assertEqual(state, streamplanner_golive.LIVE)
        edit.assert_not_called()
