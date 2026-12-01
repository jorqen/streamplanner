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

### Task 8: CLI создания и состояние событий

**Files:**
- Modify: `scripts/streamplanner_setup.py`
- Test: `tests/test_setup_create.py`
- Runtime: `%LOCALAPPDATA%/StreamPlanner/app-state.json`

**Interfaces:**
- CLI: `python scripts/streamplanner_setup.py create --template sunday --when "2026-11-29 10:00" [--test]`; `--test` используется только диагностикой и всегда создаёт карточки по ссылке.
- `save_event(template_id, when, results) -> None`; повтор заменяет запись того же `template_id + when`.

- [ ] **Step 1: Написать тесты состояния и отсутствия OBS**

```python
import datetime
import json
import os
import tempfile
import unittest
from unittest import mock
from streamplanner_core import BroadcastInfo
from streamplanner_setup import save_event


class TestState(unittest.TestCase):
    def test_event_replaced_by_template_and_time(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "state.json")
            when = datetime.datetime(2026, 11, 29, 10, 0)
            info = BroadcastInfo("youtube", "yt-1", "admin", True)
            save_event(path, "sunday", when, {"youtube": info})
            info2 = BroadcastInfo("youtube", "yt-1", "admin", False)
            save_event(path, "sunday", when, {"youtube": info2})
            state = json.load(open(path, encoding="utf-8"))
            self.assertEqual(len(state["events"]), 1)
            self.assertFalse(state["events"][0]["platforms"]["youtube"]["created"])
            self.assertEqual(state["last_template"], "sunday")


class TestNoObs(unittest.TestCase):
    def test_setup_has_no_obs_control(self):
        import streamplanner_setup
        source = open(streamplanner_setup.__file__, encoding="utf-8").read()
        self.assertNotIn("StartStream", source)
        self.assertNotIn("StopStream", source)
        self.assertNotIn("obs-multi-rtmp", source)
```

- [ ] **Step 2: Запустить тесты**

Run: `python -m unittest tests.test_setup_create -v`
Expected: `save_event` отсутствует либо старый setup содержит OBS.

- [ ] **Step 3: Реализовать сохранение и небольшой CLI**

```python
STATE_PATH = os.path.join(os.environ.get("LOCALAPPDATA", ""), "StreamPlanner", "app-state.json")


def save_event(path, template_id, when, results):
    try:
        with open(path, encoding="utf-8") as handle:
            state = json.load(handle)
    except (OSError, ValueError):
        state = {}
    event = {
        "template_id": template_id, "when": when.isoformat(),
        "platforms": {name: vars(info) for name, info in results.items()},
    }
    events = [item for item in state.get("events", [])
              if not (item.get("template_id") == template_id
                      and item.get("when") == when.isoformat())]
    events.append(event)
    state.update({"events": events, "last_template": template_id,
                  "last_when": when.isoformat()})
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(state, handle, ensure_ascii=False, indent=2)
```

CLI создаёт три адаптера, вызывает только `create_broadcasts`, сохраняет успешные ID, печатает admin-URL и возвращает `1` при любой ошибке. Он не создаёт планировщик, не вызывает go-live и не открывает браузер. Время дальше 90 дней отклоняется; предупреждение о округлении RUTUBE выводится до создания.

- [ ] **Step 4: Прогнать локальные тесты**

Run: `python -m unittest tests.test_setup_create -v`
Expected: 2 теста, `OK`.
