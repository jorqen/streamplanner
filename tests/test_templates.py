# -*- coding: utf-8 -*-
import os
import sys
import unittest

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
sys.path.insert(0, SCRIPTS)

from streamplanner_templates import get_template, load_config, load_config_from_dict  # noqa: E402


def _valid_template(tid="sunday"):
    return {
        "id": tid, "name": "Воскресное служение",
        "common": {"title": "Служение {date}", "description": "", "cover": "assets/sunday-service.jpg",
                   "start_time": "10:00", "access": "public"},
        "youtube": {"stream_id": "stream-1", "category_id": "22"},
        "vk": {"group_id": 226905947},
        "rutube": {"category_id": 63},
    }


class TestTemplates(unittest.TestCase):
    def test_project_config_is_valid_v2(self):
        config = load_config()
        template = get_template(config, "sunday")
        self.assertIn("{date}", template["common"]["title"])
        self.assertTrue(template["youtube"]["stream_id"])

    def test_missing_templates_rejected(self):
        with self.assertRaises(ValueError):
            load_config_from_dict({"title": "старый формат"})

    def test_duplicate_ids_rejected(self):
        with self.assertRaises(ValueError):
            load_config_from_dict({"version": 2, "templates": [_valid_template(), _valid_template()]})

    def test_multiple_templates_lookup(self):
        config = load_config_from_dict({"version": 2, "templates": [
            _valid_template("sunday"), _valid_template("special")]})
        self.assertEqual(get_template(config, "special")["id"], "special")
        with self.assertRaises(ValueError):
            get_template(config, "unknown")


if __name__ == "__main__":
    unittest.main()
