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

### Task 6: Адаптер RUTUBE с сохранением записи

**Files:**
- Modify: `scripts/rutube_live.py`
- Test: `tests/test_rutube_platform.py`

**Interfaces:**
- `RutubePlatform` реализует `LivePlatform`; боевые карточки используют `permkey`, тестовые — нет.

- [ ] **Step 1: Написать тесты payload**

```python
import datetime
import unittest
from unittest import mock
from rutube_live import RutubePlatform


class TestRutubePlatform(unittest.TestCase):
    def test_create_saves_stream_and_enables_chat(self):
        client = mock.Mock()
        client.list_streams.return_value = []
        client.category_id.return_value = 63
        client.create_stream.return_value = {"video": "id-1"}
        client.get_stream.return_value = {"video": "id-1", "key_type": "permanent"}
        client.stream_credentials.return_value = ("server", "key")
        platform = RutubePlatform(client=client)
        template = {
            "common": {"title": "T", "description": "D", "cover": ""},
            "rutube": {"category": "Религия", "hidden": False, "auto_start": True,
                       "save_stream": True, "chat": True, "comments": True,
                       "permanent_key": True},
        }
        info = platform.ensure_broadcast(template, datetime.datetime(2026, 11, 29, 10, 0), test=False)
        kwargs = client.create_stream.call_args.kwargs
        self.assertTrue(kwargs["save_stream"])
        self.assertFalse(kwargs["hide_chat"])
        self.assertFalse(kwargs["hide_comments"])
        self.assertTrue(kwargs["auto_start"])
        self.assertEqual(info.broadcast_id, "id-1")
        client.enable_permanent_key.assert_not_called()

    def test_test_card_does_not_take_permanent_key(self):
        client = mock.Mock()
        client.list_streams.return_value = []
        client.category_id.return_value = 63
        client.create_stream.return_value = {"video": "test-1"}
        client.get_stream.return_value = {"video": "test-1"}
        client.stream_credentials.return_value = ("server", "key")
        platform = RutubePlatform(client=client)
        platform.ensure_broadcast({
            "common": {"title": "T", "description": "", "cover": ""},
            "rutube": {"category": "Религия", "auto_start": True,
                       "save_stream": True, "permanent_key": True}},
            datetime.datetime(2026, 11, 29, 10, 0), test=True)
        client.enable_permanent_key.assert_not_called()
        self.assertTrue(client.create_stream.call_args.kwargs["link_only"])
```

- [ ] **Step 2: Запустить тесты**

Run: `python -m unittest tests.test_rutube_platform -v`
Expected: адаптер отсутствует.

- [ ] **Step 3: Расширить создание и добавить адаптер**

В `RutubeLive.create_stream` добавить параметры `save_stream=True`, `hide_chat=False`, `hide_comments=False` и поля в JSON payload:

```python
payload.update({
    "save_stream": bool(save_stream),
    "hide_chat": bool(hide_chat),
    "hide_comments": bool(hide_comments),
})
```

Добавить `import datetime` в начало `rutube_live.py` и реализовать:

```python
from streamplanner_core import BroadcastInfo, BroadcastState


def _rutube_admin_url(stream):
    return "https://studio.rutube.ru/stream/" + (stream.get("_id") or stream["video"])


class RutubePlatform:
    name = "rutube"

    def __init__(self, client=None):
        self.client = client or RutubeLive()

    def ensure_broadcast(self, template, when, *, test):
        common = template["common"]
        settings = template["rutube"]
        for stream in self.client.list_streams(statuses=("wait",)):
            if stream.get("title") != common["title"]:
                continue
            planned = stream.get("planned_start_time")
            if planned and planned != when.strftime("%Y-%m-%dT%H:%M:%S"):
                continue
            return BroadcastInfo(self.name, stream["video"], _rutube_admin_url(stream), False)
        stream = self.client.create_stream(
            common["title"], when, self.client.category_id(settings.get("category", "Религия")),
            description=common.get("description", ""), link_only=test or settings.get("hidden", False),
            auto_start=settings.get("auto_start", False), save_stream=True,
            hide_chat=not settings.get("chat", True),
            hide_comments=not settings.get("comments", True),
        )
        if not test and settings.get("permanent_key", True) and stream.get("key_type") != "permanent":
            self.client.enable_permanent_key(stream["video"])
        cover = common.get("cover", "")
        if cover and os.path.exists(cover):
            self.client.set_thumbnail(stream["video"], cover)
        return BroadcastInfo(self.name, stream["video"], _rutube_admin_url(stream), True)

    def get_broadcast(self, broadcast_id):
        stream = self.client.get_stream(broadcast_id)
        planned = stream.get("planned_start_time")
        finished = stream.get("stream_status") == "done"
        return BroadcastState(
            broadcast_id,
            datetime.datetime.fromisoformat(planned) if planned else None,
            stream.get("stream_status") == "actual" and stream.get("access_status") != "public",
            stream.get("stream_status") == "actual" and stream.get("access_status") == "public",
            finished,
            stream.get("source_url") if finished and stream.get("save_stream") else None,
        )

    def delete_broadcast(self, broadcast_id):
        self.client.delete_stream(broadcast_id)

    def export_settings(self, source_id):
        stream = self.client.get_stream(source_id)
        return {
            "common": {"title": stream.get("title", ""),
                       "description": stream.get("description", ""),
                       "cover_url": stream.get("thumbnail_url", ""),
                       "access": "unlisted" if stream.get("is_hidden") else "public",
                       "chat": not stream.get("hide_chat", False),
                       "comments": not stream.get("hide_comments", False)},
            "platform": {"category_id": stream.get("category"),
                         "hidden": bool(stream.get("is_hidden")),
                         "auto_start": False, "save_stream": True,
                         "chat": not stream.get("hide_chat", False),
                         "comments": not stream.get("hide_comments", False),
                         "permanent_key": True},
        }
```

- [ ] **Step 4: Прогнать тесты**

Run: `python -m unittest tests.test_rutube_platform -v`
Expected: 2 теста, `OK`.
