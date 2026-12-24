# -*- coding: utf-8 -*-
import datetime
import os
import sys
import unittest

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
sys.path.insert(0, SCRIPTS)

from streamplanner_core import (BroadcastInfo, create_broadcasts,  # noqa: E402
                                format_title, friendly_error)


class FakePlatform:
    def __init__(self, name, error=None):
        self.name = name
        self.error = error
        self.calls = []

    def create_broadcast(self, template, when):
        self.calls.append((template["id"], when))
        if self.error:
            raise RuntimeError(self.error)
        return BroadcastInfo(self.name, "id-1", "https://admin.example/id-1", True)


class TestOrchestrator(unittest.TestCase):
    def setUp(self):
        self.when = datetime.datetime(2026, 12, 20, 10, 0)
        self.template = {"id": "sunday"}

    def test_direct_create_and_partial_errors(self):
        platforms = {name: FakePlatform(name) for name in ("youtube", "vk", "rutube")}
        platforms["vk"].error = "сессия истекла"
        results, errors = create_broadcasts(platforms, self.template, self.when)
        self.assertEqual(set(results), {"youtube", "rutube"})
        self.assertEqual(errors, {"vk": "сессия истекла"})
        for platform in platforms.values():
            self.assertEqual(platform.calls, [("sunday", self.when)])

    def test_existing_cards_are_reused_without_recreate(self):
        platforms = {"youtube": FakePlatform("youtube"), "vk": FakePlatform("vk")}
        existing = {"youtube": BroadcastInfo("youtube", "yt-old", "https://yt", False)}
        results, errors = create_broadcasts(platforms, self.template, self.when,
                                            existing=existing)
        self.assertEqual(errors, {})
        self.assertEqual(platforms["youtube"].calls, [])
        self.assertEqual(results["youtube"].broadcast_id, "yt-old")
        self.assertEqual(len(platforms["vk"].calls), 1)

    def test_progress_events(self):
        platforms = {"youtube": FakePlatform("youtube"),
                     "vk": FakePlatform("vk", error="сессия истекла")}
        events = []
        create_broadcasts(platforms, self.template, self.when,
                          on_progress=lambda name, state, payload=None:
                          events.append((name, state)))
        self.assertEqual(events, [("youtube", "start"), ("youtube", "done"),
                                  ("vk", "start"), ("vk", "error")])

    def test_format_title_substitutes_date(self):
        template = {"common": {"title": "Воскресное служение {date} — Церковь"}}
        self.assertEqual(format_title(template, self.when),
                         "Воскресное служение 20.12.2026 — Церковь")

    def test_friendly_errors(self):
        self.assertIn("Google", friendly_error("youtube", "OAuth invalid_grant"))
        self.assertIn("studio.rutube.ru", friendly_error("rutube", "сессия RUTUBE недействительна"))
        self.assertIn("интернет", friendly_error("vk", "сеть: timed out"))
        self.assertEqual(friendly_error("vk", "другая ошибка"), "другая ошибка")


if __name__ == "__main__":
    unittest.main()
