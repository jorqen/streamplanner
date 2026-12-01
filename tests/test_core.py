# -*- coding: utf-8 -*-
"""Тесты ядра StreamPlanner (без сети и реальных платформ).

Запуск:  python -m unittest discover -s tests -v
"""
import datetime
import os
import sys
import unittest

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
sys.path.insert(0, SCRIPTS)

from streamplanner_core import BroadcastInfo, create_broadcasts  # noqa: E402


class FakePlatform:
    def __init__(self, name, error=None):
        self.name = name
        self.error = error
        self.calls = []

    def ensure_broadcast(self, template, when, *, test):
        self.calls.append((template["id"], when, test))
        if self.error:
            raise RuntimeError(self.error)
        return BroadcastInfo(self.name, "id-1", "https://admin.example/id-1", True)


class TestOrchestrator(unittest.TestCase):
    def test_same_cycle_for_all_platforms_and_partial_errors(self):
        when = datetime.datetime(2026, 11, 29, 10, 0)
        platforms = {name: FakePlatform(name) for name in ("youtube", "vk", "rutube")}
        platforms["vk"].error = "сессия истекла"
        results, errors = create_broadcasts(platforms, {"id": "sunday"}, when)
        self.assertEqual(set(results), {"youtube", "rutube"})
        self.assertEqual(errors, {"vk": "сессия истекла"})
        for platform in platforms.values():
            self.assertEqual(platform.calls, [("sunday", when, False)])


if __name__ == "__main__":
    unittest.main()
