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
            "common": {"title": "Служение {date}", "description": "D", "cover": "",
                       "access": "public"},
            "youtube": {"stream_id": "stream-1", "category_id": "22"},
        }

    def test_create_and_bind_without_extra_get(self):
        self.platform._request = mock.Mock(side_effect=[{"id": "video-1"}, {}])
        info = self.platform.create_broadcast(
            self.template, datetime.datetime(2026, 12, 20, 10, 0))
        self.assertEqual(info.broadcast_id, "video-1")
        insert = self.platform._request.call_args_list[0]
        body = insert.kwargs["json_body"]
        self.assertEqual(body["snippet"]["title"], "Служение 20.12.2026")
        self.assertFalse(body["contentDetails"]["enableAutoStart"])
        self.assertFalse(body["contentDetails"]["enableAutoStop"])
        bind = self.platform._request.call_args_list[1]
        self.assertIn("bind", bind.args[1])
        self.assertEqual(bind.kwargs["params"]["streamId"], "stream-1")
        self.assertEqual(self.platform._request.call_count, 2)

    def test_cover_failure_does_not_block_card(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            cover = os.path.join(tmp, "cover.jpg")
            with open(cover, "wb") as fh:
                fh.write(b"image")
            self.template["common"]["cover"] = cover
            self.platform._request = mock.Mock(side_effect=[{"id": "video-1"}, {}])
            self.platform._http.request = mock.Mock(side_effect=RuntimeError("403"))
            info = self.platform.create_broadcast(
                self.template, datetime.datetime(2026, 12, 20, 10, 0))
            self.assertEqual(info.broadcast_id, "video-1")
            self.assertEqual(self.platform._http.request.call_count, 2)

    def _status_item(self, lifecycle):
        return {"items": [{"id": "v1", "status": {"lifeCycleStatus": lifecycle}}]}

    def test_go_live_already_live_makes_no_transition(self):
        self.platform._request = mock.Mock(return_value=self._status_item("live"))
        self.platform.go_live("v1")
        self.assertEqual(self.platform._request.call_count, 1)

    def test_go_live_ready_goes_through_testing(self):
        self.platform._request = mock.Mock(side_effect=[
            self._status_item("ready"), {"status": {"lifeCycleStatus": "testing"}}, {}])
        self.platform.go_live("v1")
        statuses = [c.kwargs["params"]["broadcastStatus"]
                    for c in self.platform._request.call_args_list[1:]]
        self.assertEqual(statuses, ["testing", "live"])

    def test_go_live_testing_goes_directly_live(self):
        self.platform._request = mock.Mock(side_effect=[self._status_item("testing"), {}])
        self.platform.go_live("v1")
        self.assertEqual(self.platform._request.call_args.kwargs["params"]["broadcastStatus"], "live")

    def test_go_live_finished_card_raises_clear_error(self):
        self.platform._request = mock.Mock(return_value=self._status_item("complete"))
        with self.assertRaisesRegex(RuntimeError, "complete"):
            self.platform.go_live("v1")
        self.assertEqual(self.platform._request.call_count, 1)

    def test_401_invalidates_token_and_retries_once(self):
        self.platform.oauth.invalidate = mock.Mock()
        resp_401 = mock.Mock(status_code=401, ok=False, text="unauthorized")
        resp_ok = mock.Mock(status_code=200, ok=True, body=b"{}")
        resp_ok.json.return_value = {}
        self.platform._http.request = mock.Mock(side_effect=[resp_401, resp_ok])
        self.platform._request("POST", "liveBroadcasts/transition", params={"id": "v"})
        self.platform.oauth.invalidate.assert_called_once()
        self.assertEqual(self.platform._http.request.call_count, 2)


if __name__ == "__main__":
    unittest.main()
