# -*- coding: utf-8 -*-
"""Тесты модели шаблонов трансляций (миграция конфига, независимость шаблонов)."""
import copy
import os
import sys
import unittest

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
sys.path.insert(0, SCRIPTS)

from streamplanner_templates import get_template, load_config_from_dict, merge_export  # noqa: E402


class TestTemplates(unittest.TestCase):
    def test_legacy_becomes_first_template(self):
        legacy = {
            "title": "Служение", "description": "Описание", "start_time": "10:00",
            "cover": "cover.jpg", "youtube_access": "Открытый",
            "vk_group_id": 226905947, "vk_category": "",
            "rutube_category": "Религия",
        }
        config = load_config_from_dict(legacy)
        self.assertEqual(config["version"], 2)
        template = get_template(config, "sunday")
        self.assertEqual(template["common"]["title"], "Служение")
        self.assertTrue(template["vk"]["wallpost"])
        self.assertTrue(template["vk"]["notify"])
        self.assertTrue(template["vk"]["record"])
        self.assertTrue(template["youtube"]["auto_stop"])
        self.assertTrue(template["rutube"]["save_stream"])
        self.assertFalse(template["youtube"]["auto_start"])
        self.assertFalse(template["rutube"]["auto_start"])

    def test_two_templates_with_same_title_are_distinct(self):
        config = load_config_from_dict({"title": "Одинаковое", "start_time": "10:00"})
        second = copy.deepcopy(config["templates"][0])
        second["id"] = "special"
        second["name"] = "Особое"
        config["templates"].append(second)
        self.assertIs(get_template(config, "sunday"), config["templates"][0])
        self.assertIs(get_template(config, "special"), config["templates"][1])

    def test_merge_rejects_conflicting_common_values(self):
        config = load_config_from_dict({"title": "A", "description": "A"})
        with self.assertRaisesRegex(ValueError, "description"):
            merge_export(config["templates"][0], "vk", {
                "common": {"description": "B"}, "platform": {}})

    def test_merge_keeps_platform_fields_separate(self):
        config = load_config_from_dict({"title": "A"})
        merged = merge_export(config["templates"][0], "rutube", {
            "common": {"description": "D"},
            "platform": {"category_id": 63, "save_stream": True},
        })
        self.assertEqual(merged["common"]["description"], "D")
        self.assertEqual(merged["rutube"]["category_id"], 63)
        self.assertNotIn("category_id", merged["youtube"])
