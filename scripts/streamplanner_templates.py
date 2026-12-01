# -*- coding: utf-8 -*-
"""Модель шаблонов трансляций: миграция конфига версии 1 и работа с шаблонами."""
import copy
import datetime
import json
import os

CONFIG_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "streamplanner-config.json",
)


def load_config_from_dict(data):
    if "templates" not in data:
        data = {"version": 2, "templates": [_legacy_template(data)]}
    validate_config(data)
    return data


def load_config(path=CONFIG_PATH):
    with open(path, encoding="utf-8") as handle:
        return load_config_from_dict(json.load(handle))


def get_template(config, template_id):
    for template in config["templates"]:
        if template["id"] == template_id:
            return template
    raise ValueError("Неизвестный шаблон: " + template_id)


def validate_config(config):
    ids = [item.get("id") for item in config.get("templates", [])]
    if not ids or any(not item for item in ids) or len(ids) != len(set(ids)):
        raise ValueError("ID шаблонов должны быть непустыми и уникальными")
    for template in config["templates"]:
        common = template.get("common", {})
        if not common.get("title") or not common.get("start_time"):
            raise ValueError("В шаблоне нужны title и start_time")
        datetime.datetime.strptime(common["start_time"], "%H:%M")
        for platform in ("youtube", "vk", "rutube"):
            if not isinstance(template.get(platform), dict):
                raise ValueError("Нет секции " + platform)


def merge_export(template, platform, exported):
    result = copy.deepcopy(template)
    for key, value in exported["common"].items():
        if value in (None, ""):
            continue
        old = result["common"].get(key)
        if old not in (None, "") and old != value:
            raise ValueError("Конфликт общего поля " + key)
        result["common"][key] = value
    result[platform].update(exported["platform"])
    return result


def _legacy_template(old):
    return {
        "id": "sunday",
        "name": "Воскресное служение",
        "common": {
            "title": old.get("title", ""),
            "description": old.get("description", ""),
            "cover": old.get("cover", ""),
            "start_time": old.get("start_time", "10:00"),
            "access": "public",
            "chat": True,
            "comments": True,
        },
        "youtube": {
            "stream_id": "", "auto_start": False, "auto_stop": True,
            "monitor_stream": True, "record_from_start": True,
        },
        "vk": {
            "group_id": old.get("vk_group_id", 226905947),
            "category": old.get("vk_category", ""),
            "preview": True, "wallpost": True, "notify": True,
            "record": True, "native_fields": {},
        },
        "rutube": {
            "category": old.get("rutube_category", "Религия"),
            "category_id": None, "hidden": False, "auto_start": False,
            "save_stream": True, "chat": True, "comments": True,
            "permanent_key": True,
        },
    }
