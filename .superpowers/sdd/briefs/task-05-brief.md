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

### Task 5: Адаптер VK и полный перенос записываемых полей

**Files:**
- Modify: `scripts/vk_live.py`
- Test: `tests/test_vk_platform.py`

**Interfaces:**
- `VKPlatform` реализует `LivePlatform`.
- `broadcast_id` имеет форму `<channel>/<slot>`; admin-URL строится отдельно по video ID.
- `native_fields` содержит только записываемые поля, полученные экспортом; read-only ответ и секреты туда не попадают.

- [ ] **Step 1: Написать тесты обязательных полей и запрета текущих карточек**

```python
import datetime
import unittest
from unittest import mock
from vk_live import VKPlatform


class TestVKPlatform(unittest.TestCase):
    def test_create_includes_announcement_preview_and_record(self):
        client = mock.Mock()
        client.upcoming_videos.return_value = []
        client.create_stream.return_value = ({"data": {
            "streamSlot": {"id": 1}, "video": {"vkVideoId": 456}}}, "channel")
        client.get_stream.return_value = {"data": {"streamSlot": {}}}
        platform = VKPlatform(client=client)
        template = {
            "common": {"title": "T", "description": "D", "access": "public"},
            "vk": {"group_id": 1, "category": "", "preview": True,
                   "wallpost": True, "notify": True, "record": True,
                   "native_fields": {"description_data": "exported"}},
        }
        info = platform.ensure_broadcast(template, datetime.datetime(2026, 11, 29, 10, 0), test=False)
        kwargs = client.create_stream.call_args.kwargs
        self.assertTrue(kwargs["preview"])
        self.assertTrue(kwargs["wallpost"])
        self.assertTrue(kwargs["notify"])
        self.assertTrue(kwargs["record"])
        self.assertEqual(kwargs["settings"]["description_data"], "exported")
        self.assertEqual(kwargs["permissions"], "public")
        self.assertEqual(info.broadcast_id, "channel/sl_1")

    def test_actual_slot_is_not_reused(self):
        client = mock.Mock()
        client.upcoming_videos.return_value = [{"id": 456}]
        client.live_info.return_value = ("sl_1", "channel")
        client.get_stream.return_value = {"data": {"streamSlot": {
            "plannedAt": datetime.datetime(2026, 11, 29, 10, 0).timestamp(),
            "isOnline": True,
        }}}
        platform = VKPlatform(client=client)
        with self.assertRaisesRegex(RuntimeError, "уже идёт"):
            platform.ensure_broadcast({"common": {"title": "T", "access": "public"},
                                       "vk": {"group_id": 1}},
                                      datetime.datetime(2026, 11, 29, 10, 0), test=False)
```

- [ ] **Step 2: Запустить тесты**

Run: `python -m unittest tests.test_vk_platform -v`
Expected: `VKPlatform` отсутствует.

- [ ] **Step 3: Добавить `settings` в создание и реализовать адаптер**

В `VKLive.create_stream` добавить параметр `settings=None` и после формирования текущего payload применить только экспортированные записываемые поля:

```python
if settings:
    payload.update(settings)
```

Обязательные поля выставлять после `payload.update(settings)`, чтобы тестовый доступ, предпросмотр, пост, уведомления и запись не могли быть случайно переопределены:

```python
payload.update({
    "vk_permissions": permissions,
    "use_stream_preview_mode": "true" if preview else "false",
    "is_vk_wallpost_create": "true" if wallpost else "false",
    "is_vk_notify_followers": "true" if notify else "false",
    "is_should_record": "true" if record else "false",
    "is_chat_disabled": "false" if chat else "true",
    "planned_at": str(int(when_local.timestamp())),
})
```

Реализовать адаптер в том же файле:

Добавить `import datetime` в начало `vk_live.py`, метод `video_get` в `VKLive` и адаптер:

```python
from streamplanner_core import BroadcastInfo, BroadcastState

WRITABLE_VK_FIELDS = frozenset({
    "category_id", "description_data", "is_chat_disabled", "is_playback_disabled",
    "is_should_record", "is_vk_wallpost_create", "is_vk_notify_followers",
    "use_stream_preview_mode", "vk_additional_url",
})


def _vk_admin_url(video_id):
    return ("https://cabinet.vkvideo.ru/dashboard/"
            "?section=video_video_analytics&vid=%s" % video_id)


class VKLive:
    def video_get(self, group_id, source_id):
        import requests as _rq
        token_path = os.path.join(os.path.dirname(SESSION_PATH), "vk-api-token.json")
        with open(token_path, encoding="utf-8") as handle:
            token = json.load(handle)["token"]
        response = _rq.get("https://api.vk.com/method/video.get", params={
            "access_token": token, "v": "5.199", "owner_id": -abs(group_id),
            "videos": "%d_%d" % (-abs(group_id), int(source_id)),
        }, timeout=30)
        body = response.json()
        if "error" in body:
            raise VKError("VK video.get: " + str(body["error"].get("error_msg"))[:200])
        items = (body.get("response") or {}).get("items") or []
        if not items:
            raise VKError("VK: исходное видео не найдено")
        return items[0]


class VKPlatform:
    name = "vk"

    def __init__(self, client=None):
        self.client = client or VKLive()
        self._group_id = 226905947

    def ensure_broadcast(self, template, when, *, test):
        common = template["common"]
        settings = template["vk"]
        group_id = int(settings["group_id"])
        self._group_id = group_id
        for item in self.client.upcoming_videos(group_id, common["title"]):
            slot, channel = self.client.live_info(-abs(group_id), item["id"])
            stream = self.client.get_stream(channel, slot)
            state = stream.get("data", stream).get("streamSlot") or {}
            if state.get("plannedAt") and abs(state["plannedAt"] - when.timestamp()) > 600:
                continue
            if state.get("isOnline"):
                raise RuntimeError("VK: карточка на это время уже идёт")
            return BroadcastInfo(self.name, channel + "/" + slot,
                _vk_admin_url(item["id"]), False)
        category_id = None
        if settings.get("category"):
            category_id = self.client.category_id_by_name(settings["category"])
        created, channel = self.client.create_stream(
            group_id, common["title"], when,
            preview=settings.get("preview", True), wallpost=settings.get("wallpost", True),
            notify=settings.get("notify", True), chat=True,
            record=settings.get("record", True), category_id=category_id,
            permissions="by_link" if test else common.get("access", "public"),
            settings=settings.get("native_fields", {}),
        )
        data = created.get("data", created)
        slot = "sl_%s" % data["streamSlot"]["id"]
        video_id = data["video"]["vkVideoId"]
        return BroadcastInfo(self.name, channel + "/" + slot,
            _vk_admin_url(video_id), True)

    def get_broadcast(self, broadcast_id):
        channel, slot = broadcast_id.split("/", 1)
        stream = self.client.get_stream(channel, slot)
        data = stream.get("data", stream)
        state = data.get("streamSlot") or {}
        planned = state.get("plannedAt")
        status = str(state.get("state") or state.get("status") or "").lower()
        video_id = (data.get("video") or {}).get("vkVideoId")
        item = self.client.video_get(self._group_id, video_id) if video_id else {}
        finished = (status in ("done", "finished", "complete", "completed")
                    or item.get("live_status") == "finished")
        recording = None
        if finished and item.get("files"):
            recording = "https://vkvideo.ru/video%d_%d" % (-abs(self._group_id), int(video_id))
        return BroadcastState(
            broadcast_id,
            datetime.datetime.fromtimestamp(planned) if planned else None,
            bool(state.get("isOnline") and state.get("isInPreviewMode")),
            bool(state.get("isOnline") and not state.get("isInPreviewMode")),
            finished, recording,
        )

    def delete_broadcast(self, broadcast_id):
        channel, slot = broadcast_id.split("/", 1)
        self.client.delete_stream(channel, slot)

    def export_settings(self, source_id):
        self._group_id = 226905947
        item = self.client.video_get(self._group_id, source_id)
        slot, channel = self.client.live_info(-self._group_id, int(source_id))
        stream = self.client.get_stream(channel, slot)
        data = stream.get("data", stream)
        state = data.get("streamSlot") or {}
        native = {key: value for key, value in state.items() if key in WRITABLE_VK_FIELDS}
        return {
            "common": {"title": item.get("title", ""),
                       "description": item.get("description", ""),
                       "cover_url": max(item.get("image", []), key=lambda x: x.get("width", 0), default={}).get("url", ""),
                       "access": "public"},
            "platform": {"group_id": self._group_id, "preview": True,
                         "wallpost": True, "notify": True, "record": True,
                         "native_fields": native},
        }
```

Состав `WRITABLE_VK_FIELDS` сверяется с read-only экспортом и фактическими create/update запросами Studio. В него не включаются credentials, tokens, IDs, plannedAt, isOnline, isInPreviewMode, статусы и статистика. Если фактический контракт описания использует не `description_data`, в конфиг попадает наблюдаемое записываемое имя. URL записи не печатается.

- [ ] **Step 4: Прогнать тесты**

Run: `python -m unittest tests.test_vk_platform -v`
Expected: 2 теста, `OK`; сетевых вызовов нет.
