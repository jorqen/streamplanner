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

### Task 2: Единые типы и оркестратор

**Files:**
- Create: `scripts/streamplanner_core.py`
- Test: `tests/test_core.py`

**Interfaces:**
- `BroadcastInfo(platform: str, broadcast_id: str, admin_url: str, created: bool)`.
- `BroadcastState(broadcast_id: str, scheduled_for: datetime | None, preview: bool, live: bool, finished: bool, recording_url: str | None)`.
- `create_broadcasts(platforms, template, when, test=False) -> (results, errors)`; ошибки содержат только безопасный текст.

- [ ] **Step 1: Написать контрактный тест общего цикла**

```python
import datetime
import unittest
from streamplanner_core import BroadcastInfo, create_broadcasts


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
```

- [ ] **Step 2: Запустить контрактный тест**

Run: `python -m unittest tests.test_core.TestOrchestrator -v`
Expected: FAIL, `streamplanner_core` отсутствует.

- [ ] **Step 3: Реализовать типы и Protocol**

```python
from __future__ import annotations

import datetime
from dataclasses import dataclass
from typing import Mapping, Protocol


@dataclass(frozen=True)
class BroadcastInfo:
    platform: str
    broadcast_id: str
    admin_url: str
    created: bool


@dataclass(frozen=True)
class BroadcastState:
    broadcast_id: str
    scheduled_for: datetime.datetime | None
    preview: bool
    live: bool
    finished: bool
    recording_url: str | None


class LivePlatform(Protocol):
    name: str

    def export_settings(self, source_id: str) -> dict: ...
    def ensure_broadcast(
        self, template: dict, when: datetime.datetime, *, test: bool
    ) -> BroadcastInfo: ...
    def get_broadcast(self, broadcast_id: str) -> BroadcastState: ...
    def delete_broadcast(self, broadcast_id: str) -> None: ...


def create_broadcasts(
    platforms: Mapping[str, LivePlatform],
    template: dict,
    when: datetime.datetime,
    test: bool = False,
):
    results = {}
    errors = {}
    for name, platform in platforms.items():
        try:
            results[name] = platform.ensure_broadcast(template, when, test=test)
        except Exception as exc:
            errors[name] = str(exc)
    return results, errors
```

- [ ] **Step 4: Прогнать контрактный тест**

Run: `python -m unittest tests.test_core.TestOrchestrator -v`
Expected: PASS.
