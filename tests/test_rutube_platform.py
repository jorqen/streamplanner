# -*- coding: utf-8 -*-
import datetime
import os
import sys
import unittest
from unittest import mock

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
sys.path.insert(0, SCRIPTS)

from rutube_live import RutubePlatform  # noqa: E402


class TestRutubePlatform(unittest.TestCase):
    def test_create_saves_stream_and_enables_chat(self):
        client = mock.Mock()
        client.list_streams.return_value = []
        client.category_id.return_value = 63
        client.create_stream.return_value = {"video": "id-1"}
        client.get_stream.return_value = {"video": "id-1", "key_type": "permanent"}
        client.stream_credentials.return_value = ("server", "key")
        platform = RutubePlatform(client=client)
        template = {
            "common": {"title": "T", "description": "D", "cover": ""},
            "rutube": {"category": "Религия", "hidden": False, "auto_start": True,
                       "save_stream": True, "chat": True, "comments": True,
                       "permanent_key": True},
        }
        info = platform.ensure_broadcast(template, datetime.datetime(2026, 11, 29, 10, 0), test=False)
        kwargs = client.create_stream.call_args.kwargs
        self.assertTrue(kwargs["save_stream"])
        self.assertFalse(kwargs["hide_chat"])
        self.assertFalse(kwargs["hide_comments"])
        self.assertTrue(kwargs["auto_start"])
        self.assertEqual(info.broadcast_id, "id-1")
        client.enable_permanent_key.assert_not_called()

    def test_test_card_does_not_take_permanent_key(self):
        client = mock.Mock()
        client.list_streams.return_value = []
        client.category_id.return_value = 63
        client.create_stream.return_value = {"video": "test-1"}
        client.get_stream.return_value = {"video": "test-1"}
        client.stream_credentials.return_value = ("server", "key")
        platform = RutubePlatform(client=client)
        platform.ensure_broadcast({
            "common": {"title": "T", "description": "", "cover": ""},
            "rutube": {"category": "Религия", "auto_start": True,
                       "save_stream": True, "permanent_key": True}},
            datetime.datetime(2026, 11, 29, 10, 0), test=True)
        client.enable_permanent_key.assert_not_called()
        self.assertTrue(client.create_stream.call_args.kwargs["link_only"])

    def test_existing_card_missing_cover_gets_it(self):
        import os
        import tempfile
        from unittest import mock
        client = mock.Mock()
        when = datetime.datetime(2026, 11, 29, 10, 0)
        client.list_streams.return_value = [{
            "video": "rt-1", "title": "T",
            "planned_start_time": when.strftime("%Y-%m-%dT%H:%M:%S"),
            "thumbnail_url": ""}]
        platform = RutubePlatform(client=client)
        with tempfile.TemporaryDirectory() as tmp:
            cover = os.path.join(tmp, "cover.jpg")
            with open(cover, "wb") as handle:
                handle.write(b"image")
            template = {"common": {"title": "T", "cover": cover},
                        "rutube": {"category": "Религия"}}
            info = platform.ensure_broadcast(template, when, test=False)
            self.assertFalse(info.created)
            client.set_thumbnail.assert_called_once_with("rt-1", cover)
            client.create_stream.assert_not_called()
