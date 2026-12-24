# -*- coding: utf-8 -*-
import datetime
import os
import sys
import unittest

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
sys.path.insert(0, SCRIPTS)

from streamplanner_app import (build_create_command, initial_values,  # noqa: E402
                               parse_status_line, status_presentation,
                               COLOR_BUSY, COLOR_ERROR, COLOR_OK)


class TestApp(unittest.TestCase):
    def test_command_uses_selected_template(self):
        command = build_create_command("special", datetime.datetime(2026, 12, 20, 10, 0))
        self.assertEqual(command[-5:], ["create", "--template", "special", "--when", "2026-12-20 10:00"])

    def test_initial_values_choose_next_sunday_if_past(self):
        config = {"templates": [{"id": "sunday", "name": "Воскресное",
                                 "common": {"start_time": "10:00"}}]}
        values = initial_values(config, {"last_when": "2026-12-20T10:00:00"},
                                now=datetime.datetime(2026, 12, 20, 11, 0))
        self.assertEqual(values["date"], "27.12.2026")

    def test_status_parsing_and_presentation(self):
        self.assertIsNone(parse_status_line("plain"))
        event = parse_status_line('@@STATUS@@ {"step": "platform", "platform": "vk", "state": "start"}')
        self.assertEqual(event["platform"], "vk")
        self.assertEqual(status_presentation(event)[2], COLOR_BUSY)
        _, _, color = status_presentation({"step": "finish", "ok": True, "message": "Готово"})
        self.assertEqual(color, COLOR_OK)
        _, _, color = status_presentation({"step": "finish", "ok": False, "message": "Ошибка"})
        self.assertEqual(color, COLOR_ERROR)


if __name__ == "__main__":
    unittest.main()
