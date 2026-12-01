# StreamPlanner Native API Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Создать простую программу с несколькими шаблонами, которая через единый API-интерфейс создаёт карточки YouTube, VK и RUTUBE, а запуск, завершение и сохранение эфира выполняют сами платформы.

**Architecture:** Общий оркестратор вызывает три адаптера `LivePlatform`: новый `YouTubePlatform` через официальный YouTube Data API v3 и существующие низкоуровневые клиенты VK/RUTUBE. Шаблоны и ID событий хранятся локально без секретов; OBS и планировщик не участвуют в основном сценарии. Нативные запуск и завершение включаются только после скрытой сквозной проверки.

**Tech Stack:** Python 3, стандартная библиотека, `requests`, `tkinter`, `unittest`, YouTube Data API v3, существующие внутренние API VK Video и RUTUBE Studio.

## Global Constraints

- Основной сценарий не импортирует OBS, не читает/записывает его конфиг и не вызывает `StartStream`/`StopStream`.
- Fallback, webhook, Apps Script, разовые go-live задачи и наблюдатели за OBS не реализуются.
- Запуск и завершение выполняют только платформы; неподтверждённая возможность блокирует приёмку, а не заменяется обходным кодом.
- Тестовые карточки строго с доступом по ссылке; поток только в профиле OBS «Тест автозапуска».
- Рабочий профиль «Трансляции», его сцены, ключи и интеграции не изменяются.
- Секреты хранятся только в `%LOCALAPPDATA%/StreamPlanner/`; ключи, токены, cookies и приватные URL не печатаются.
- VK: пост, уведомления, предпросмотр и запись включены; YouTube: monitor preview, запись и `enableAutoStop=true`; RUTUBE: предпросмотр и `save_stream=true`.
- Основной интерфейс содержит только шаблон, дату, время, одну кнопку создания и журнал.
- Тесты: `cmd\test.cmd` или `python -m unittest discover -s tests -v`.
- Проект не является Git-репозиторием. Git не инициализировать без отдельной просьбы; шаги commit опущены.

### Task 1: Модель нескольких шаблонов

**Files:**
- Create: `scripts/streamplanner_templates.py`
- Test: `tests/test_templates.py`
- Modify later: `streamplanner-config.json`

**Interfaces:**
- Produces: `load_config(path) -> dict`, `get_template(config, template_id) -> dict`, `merge_export(template, platform, exported) -> dict`.
- `exported` всегда имеет форму `{"common": dict, "platform": dict}`.

- [ ] **Step 1: Написать падающие тесты миграции и независимости шаблонов**

```python
import copy
import unittest
from streamplanner_templates import get_template, load_config_from_dict, merge_export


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
```

Добавить в `load_config` тонкую функцию `load_config_from_dict(data)`, чтобы тесты не создавали файлы.

- [ ] **Step 2: Запустить тест и убедиться в отсутствии реализации**

Run: `python -m unittest tests.test_templates -v`
Expected: `ModuleNotFoundError: No module named 'streamplanner_templates'`.

- [ ] **Step 3: Реализовать миграцию и проверку**

```python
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
```

- [ ] **Step 4: Прогнать тесты**

Run: `python -m unittest tests.test_templates -v`
Expected: 4 теста, `OK`.
