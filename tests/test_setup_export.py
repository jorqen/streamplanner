# -*- coding: utf-8 -*-
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
sys.path.insert(0, SCRIPTS)

from streamplanner_setup import export_template  # noqa: E402


class TestExport(unittest.TestCase):
    def test_export_merges_all_adapters_and_writes_backup(self):
        exports = {
            "youtube": {"common": {"title": "T", "description": "D", "access": "public"},
                        "platform": {"stream_id": "stream-1", "auto_stop": True}},
            "vk": {"common": {"title": "T", "description": "D", "access": "public"},
                   "platform": {"wallpost": True, "notify": True, "record": True}},
            "rutube": {"common": {"title": "T", "description": "D", "access": "public"},
                       "platform": {"category_id": 63, "save_stream": True}},
        }
        platforms = {name: mock.Mock() for name in exports}
        for name, platform in platforms.items():
            platform.export_settings.return_value = exports[name]
        with tempfile.TemporaryDirectory() as tmp:
            config_path = os.path.join(tmp, "config.json")
            backup_dir = os.path.join(tmp, "backup")
            template = {"id": "sunday", "name": "Воскресное служение",
                        "common": {"title": "T", "start_time": "10:00"},
                        "youtube": {}, "vk": {}, "rutube": {}}
            with open(config_path, "w", encoding="utf-8") as handle:
                json.dump({"version": 2, "templates": [template,
                    {"id": "special", "name": "Особое", "common": {},
                     "youtube": {}, "vk": {}, "rutube": {}}]}, handle)
            merged = export_template(template, platforms,
                {"youtube": "yt", "vk": "vk", "rutube": "rt"}, config_path, backup_dir)
            self.assertEqual(merged["youtube"]["stream_id"], "stream-1")
            self.assertTrue(merged["rutube"]["save_stream"])
            self.assertTrue(os.path.exists(config_path))
            saved = json.load(open(config_path, encoding="utf-8"))
            self.assertIn("special", [item["id"] for item in saved["templates"]])
            self.assertEqual(len(os.listdir(backup_dir)), 1)
