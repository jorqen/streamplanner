# -*- coding: utf-8 -*-
"""Загрузка и валидация шаблонов трансляций (конфиг версии 2)."""
import datetime
import json
import os

CONFIG_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "streamplanner-config.json",
)


def load_config_from_dict(data):
    if data.get("version") != 2 or not isinstance(data.get("templates"), list):
        raise ValueError("streamplanner-config.json должен быть версии 2")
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
    templates = config["templates"]
    ids = [item.get("id") for item in templates]
    if not ids or any(not item for item in ids) or len(ids) != len(set(ids)):
        raise ValueError("ID шаблонов должны быть непустыми и уникальными")
    for template in templates:
        common = template.get("common", {})
        if not common.get("title") or not common.get("start_time"):
            raise ValueError("В шаблоне нужны title и start_time")
        datetime.datetime.strptime(common["start_time"], "%H:%M")
        for platform in ("youtube", "vk", "rutube"):
            if not isinstance(template.get(platform), dict):
                raise ValueError("Нет секции " + platform)
        if not template["youtube"].get("stream_id"):
            raise ValueError("В шаблоне нужен youtube.stream_id")
