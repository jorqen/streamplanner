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

### Task 7: Экспорт сегодняшних карточек и создание полного шаблона

**Files:**
- Modify: `scripts/streamplanner_setup.py`
- Modify: `streamplanner-config.json`
- Create: `assets/sunday-service.jpg`
- Test: `tests/test_setup_export.py`

**Interfaces:**
- CLI: `python scripts/streamplanner_setup.py export --template sunday --youtube-source S9zgMWZYIUo --vk-source 456239217 --rutube-source 087f1afa16784b7ac67f265594a36f20`.
- Экспорт ничего не создаёт и не изменяет на платформах.

- [ ] **Step 1: Написать тест экспорта без сети**

```python
import os
import tempfile
import unittest
from unittest import mock
from streamplanner_setup import export_template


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
```

- [ ] **Step 2: Запустить тест**

Run: `python -m unittest tests.test_setup_export -v`
Expected: `export_template` отсутствует.

- [ ] **Step 3: Реализовать экспорт и безопасную запись**

```python
import copy
import datetime
import json
import os
import shutil

import requests

from streamplanner_templates import merge_export


def export_template(template, platforms, source_ids, config_path, backup_dir):
    os.makedirs(backup_dir, exist_ok=True)
    existing = {}
    if os.path.exists(config_path):
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        shutil.copy2(config_path, os.path.join(backup_dir, "config-" + stamp + ".json"))
        with open(config_path, encoding="utf-8") as handle:
            existing = json.load(handle)
    other_templates = [item for item in existing.get("templates", [])
                       if item.get("id") != template["id"]]
    merged = copy.deepcopy(template)
    unsupported = {}
    cover_urls = {}
    for name in ("youtube", "vk", "rutube"):
        exported = copy.deepcopy(platforms[name].export_settings(source_ids[name]))
        cover_urls[name] = exported["common"].pop("cover_url", "")
        merged = merge_export(merged, name, exported)
        unsupported[name] = exported.get("unsupported", [])
    if any(unsupported.values()):
        raise RuntimeError("Неперенесённые поля: " + json.dumps(unsupported, ensure_ascii=False))
    cover_url = cover_urls["youtube"] or cover_urls["vk"] or cover_urls["rutube"]
    if cover_url:
        response = requests.get(cover_url, timeout=60)
        response.raise_for_status()
        content_type = response.headers.get("Content-Type", "").split(";", 1)[0]
        if content_type not in ("image/jpeg", "image/png"):
            raise RuntimeError("Исходная обложка не является JPEG/PNG")
        filename = "sunday-service" if template["id"] == "sunday" else template["id"]
        relative = "assets/" + filename + ".jpg"
        destination = os.path.join(os.path.dirname(config_path), relative)
        os.makedirs(os.path.dirname(destination), exist_ok=True)
        with open(destination, "wb") as handle:
            handle.write(response.content)
        merged["common"]["cover"] = relative
    config = {"version": 2, "templates": other_templates + [merged]}
    with open(config_path, "w", encoding="utf-8") as handle:
        json.dump(config, handle, ensure_ascii=False, indent=2)
    return merged
```

Приоритет обложки — максимальная версия YouTube, затем VK и RUTUBE. Перед записью визуально сравнить её с обложками исходных карточек; URL и signed-параметры не печатать. Если изображения различаются, экспорт остановить и показать пользователю три локальные копии для выбора, не подменяя выбор автоматикой.

- [ ] **Step 4: Выполнить read-only экспорт**

Сначала обновить истекшую VK-сессию существующей командой `python scripts/vk_live.py capture-tokens` и один раз выполнить `python scripts/youtube_oauth.py auth`. Затем запустить команду экспорта из Interfaces.

Expected: в конфиге один полный шаблон, обложка локальная, секреты отсутствуют. Проверить:

Run: `python -c "import json; d=json.load(open('streamplanner-config.json',encoding='utf-8')); t=d['templates'][0]; assert t['youtube']['stream_id']; assert t['rutube']['save_stream']; assert t['vk']['wallpost'] and t['vk']['notify'] and t['vk']['record']; print(t['id'], t['common']['title'])"`
Expected: `sunday` и название служения, без дополнительных данных.
