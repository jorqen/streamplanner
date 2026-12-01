# -*- coding: utf-8 -*-
import datetime
import os
import sys
import unittest

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
sys.path.insert(0, SCRIPTS)

from streamplanner_app import build_create_command, initial_values  # noqa: E402


class TestApp(unittest.TestCase):
    def test_command_uses_selected_template(self):
        command = build_create_command("special", datetime.datetime(2026, 11, 30, 18, 30))
        self.assertEqual(command[-5:], ["create", "--template", "special", "--when", "2026-11-30 18:30"])
        self.assertNotIn("--schedule-golive", command)

    def test_last_template_is_used(self):
        config = {"templates": [{"id": "sunday", "name": "Воскресное",
                                  "common": {"start_time": "10:00"}},
                                 {"id": "special", "name": "Особое",
                                  "common": {"start_time": "18:30"}}]}
        values = initial_values(config, {"last_template": "special"})
        self.assertEqual(values["template_id"], "special")
        self.assertEqual(values["time"], "18:30")
        self.assertRegex(values["date"], r"^\d{2}\.\d{2}\.\d{4}$")

    def test_past_last_when_falls_back_to_next_sunday(self):
        config = {"templates": [{"id": "sunday", "name": "Воскресное",
                                  "common": {"start_time": "10:00"}}]}
        now = datetime.datetime(2026, 11, 28, 12, 0)
        values = initial_values(
            config, {"last_template": "sunday", "last_when": "2026-11-24T17:30:00"},
            now=now)
        self.assertEqual(values["date"], "29.11.2026")
        self.assertEqual(values["time"], "10:00")

    def test_future_last_when_is_kept(self):
        config = {"templates": [{"id": "sunday", "name": "Воскресное",
                                  "common": {"start_time": "10:00"}}]}
        now = datetime.datetime(2026, 11, 28, 12, 0)
        values = initial_values(
            config, {"last_template": "sunday", "last_when": "2026-11-29T10:00:00"},
            now=now)
        self.assertEqual(values["date"], "29.11.2026")
        self.assertEqual(values["time"], "10:00")
