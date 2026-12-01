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

---

## Карта файлов

- `scripts/streamplanner_templates.py` — миграция, проверка и объединение шаблонов.
- `scripts/streamplanner_core.py` — `BroadcastInfo`, `BroadcastState`, `LivePlatform`, общий цикл создания.
- `scripts/youtube_live.py` — OAuth и адаптер официального YouTube Data API.
- `scripts/vk_live.py` — низкоуровневый VK API и адаптер `VKPlatform`.
- `scripts/rutube_live.py` — низкоуровневый RUTUBE API и адаптер `RutubePlatform`.
- `scripts/streamplanner_setup.py` — небольшой CLI экспорта и создания, состояние событий.
- `scripts/streamplanner_app.py` — окно с одной кнопкой.
- `scripts/streamplanner_check.py` — отдельная скрытая диагностика жизненного цикла; единственный новый код, работающий с OBS.
- `scripts/obs_stream.py` — существующий websocket-клиент, остаётся только для диагностики.
- `streamplanner-config.json` — список полных шаблонов.
- `assets/sunday-service.jpg` — локальная обложка исходной трансляции.
- `tests/` — локальные тесты без сети.
- `apps-script/`, `scripts/youtube_go_live.py`, `scripts/streamplanner_golive.py`, `scripts/streamplanner_morning.py` и связанные CMD — удаляются только после нативной приёмки.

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

### Task 3: Локальный OAuth для официального YouTube API

**Files:**
- Create: `scripts/youtube_oauth.py`
- Test: `tests/test_youtube_oauth.py`
- Runtime only: `%LOCALAPPDATA%/StreamPlanner/youtube-oauth-client.json`, `youtube-token.json`

**Interfaces:**
- `YouTubeOAuth.access_token() -> str`.
- `YouTubeOAuth.authenticate() -> None` используется один раз из CLI.

- [ ] **Step 1: Написать тест обновления токена без браузера**

```python
import json
import os
import tempfile
import unittest
from unittest import mock
from youtube_oauth import YouTubeOAuth


class TestYouTubeOAuth(unittest.TestCase):
    def test_refresh_uses_local_files_and_never_prints_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            client_path = os.path.join(tmp, "client.json")
            token_path = os.path.join(tmp, "token.json")
            with open(client_path, "w", encoding="utf-8") as handle:
                json.dump({"installed": {"client_id": "id", "client_secret": "secret",
                           "token_uri": "https://oauth2.googleapis.com/token"}}, handle)
            with open(token_path, "w", encoding="utf-8") as handle:
                json.dump({"refresh_token": "refresh"}, handle)
            response = mock.Mock(status_code=200)
            response.json.return_value = {"access_token": "access", "expires_in": 3600}
            session = mock.Mock()
            session.post.return_value = response
            oauth = YouTubeOAuth(client_path, token_path, session=session)
            self.assertEqual(oauth.access_token(), "access")
            saved = json.load(open(token_path, encoding="utf-8"))
            self.assertEqual(saved["refresh_token"], "refresh")
            self.assertNotIn("client_secret", json.dumps(saved))
```

- [ ] **Step 2: Запустить тест**

Run: `python -m unittest tests.test_youtube_oauth -v`
Expected: модуль отсутствует.

- [ ] **Step 3: Реализовать OAuth**

```python
import json
import os
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

import requests

SCOPE = "https://www.googleapis.com/auth/youtube"
BASE_DIR = os.path.join(os.environ.get("LOCALAPPDATA", ""), "StreamPlanner")
CLIENT_PATH = os.path.join(BASE_DIR, "youtube-oauth-client.json")
TOKEN_PATH = os.path.join(BASE_DIR, "youtube-token.json")


class YouTubeOAuth:
    def __init__(self, client_path=CLIENT_PATH, token_path=TOKEN_PATH, session=None):
        self.client_path = client_path
        self.token_path = token_path
        self.http = session or requests.Session()

    def _client(self):
        with open(self.client_path, encoding="utf-8") as handle:
            return json.load(handle)["installed"]

    def _save(self, data):
        os.makedirs(os.path.dirname(self.token_path), exist_ok=True)
        with open(self.token_path, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=1)

    def invalidate(self):
        with open(self.token_path, encoding="utf-8") as handle:
            token = json.load(handle)
        token.pop("access_token", None)
        token.pop("expires_at", None)
        self._save(token)

    def access_token(self):
        client = self._client()
        with open(self.token_path, encoding="utf-8") as handle:
            token = json.load(handle)
        if token.get("access_token") and token.get("expires_at", 0) > time.time() + 60:
            return token["access_token"]
        response = self.http.post(client["token_uri"], data={
            "client_id": client["client_id"],
            "client_secret": client["client_secret"],
            "refresh_token": token["refresh_token"],
            "grant_type": "refresh_token",
        }, timeout=30)
        if response.status_code != 200:
            raise RuntimeError("YouTube OAuth: не удалось обновить токен")
        body = response.json()
        token.update(body)
        token["expires_at"] = time.time() + int(body.get("expires_in", 3600))
        self._save(token)
        return token["access_token"]

    def authenticate(self):
        client = self._client()
        server = HTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
        redirect = "http://127.0.0.1:%d" % server.server_port
        params = {
            "client_id": client["client_id"], "redirect_uri": redirect,
            "response_type": "code", "scope": SCOPE,
            "access_type": "offline", "prompt": "consent",
        }
        url = client["auth_uri"] + "?" + urllib.parse.urlencode(params)
        result = {}
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                result.update(urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query))
                self.send_response(200)
                self.end_headers()
                self.wfile.write("Авторизация завершена".encode("utf-8"))
            def log_message(self, *args):
                return
        server.RequestHandlerClass = Handler
        webbrowser.open(url)
        server.handle_request()
        server.server_close()
        if "code" not in result:
            raise RuntimeError("YouTube OAuth: код авторизации не получен")
        response = self.http.post(client["token_uri"], data={
            "client_id": client["client_id"], "client_secret": client["client_secret"],
            "code": result["code"][0], "grant_type": "authorization_code",
            "redirect_uri": redirect,
        }, timeout=30)
        if response.status_code != 200:
            raise RuntimeError("YouTube OAuth: обмен кода не удался")
        token = response.json()
        if "refresh_token" not in token:
            raise RuntimeError("YouTube OAuth: Google не вернул refresh token")
        token["expires_at"] = time.time() + int(token.get("expires_in", 3600))
        self._save(token)


if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["auth"]:
        YouTubeOAuth().authenticate()
        print("YouTube OAuth настроен")
    else:
        raise SystemExit("Использование: python scripts/youtube_oauth.py auth")
```

- [ ] **Step 4: Прогнать тест**

Run: `python -m unittest tests.test_youtube_oauth -v`
Expected: PASS.

### Task 4: Адаптер YouTube Data API

**Files:**
- Create: `scripts/youtube_live.py`
- Test: `tests/test_youtube_live.py`
- Uses: `scripts/youtube_oauth.py`, `scripts/streamplanner_core.py`

**Interfaces:**
- `YouTubePlatform` реализует все четыре метода `LivePlatform`.
- Тестовые карточки всегда `unlisted`; `delete_broadcast` вызывается только диагностикой.

- [ ] **Step 1: Написать тесты payload и привязки постоянного потока**

```python
import datetime
import unittest
from unittest import mock
from youtube_live import YouTubePlatform


class TestYouTubePlatform(unittest.TestCase):
    def setUp(self):
        self.platform = YouTubePlatform(oauth=mock.Mock())
        self.platform.oauth.access_token.return_value = "token"
        self.template = {
            "id": "sunday",
            "common": {"title": "Служение", "description": "D", "cover": "",
                       "access": "public"},
            "youtube": {"stream_id": "stream-1", "category_id": "29",
                        "tags": ["церковь"], "auto_start": True, "auto_stop": True,
                        "monitor_stream": True, "record_from_start": True,
                        "enable_dvr": True, "enable_embed": True,
                        "projection": "rectangular", "self_declared_made_for_kids": False},
        }

    def test_create_bind_and_verify(self):
        when = datetime.datetime(2026, 11, 29, 10, 0)
        self.platform._request = mock.Mock(side_effect=[
            {"items": []},
            {"id": "video-1"},
            {},
            {"id": "video-1", "snippet": {"scheduledStartTime": "2026-11-29T07:00:00Z"},
             "status": {"privacyStatus": "public"},
             "contentDetails": {"boundStreamId": "stream-1"}},
        ])
        self.platform._update_video_metadata = mock.Mock()
        info = self.platform.ensure_broadcast(self.template, when, test=False)
        self.assertEqual(info.broadcast_id, "video-1")
        insert = self.platform._request.call_args_list[1]
        body = insert.kwargs["json_body"]
        self.assertEqual(body["snippet"]["scheduledStartTime"], "2026-11-29T07:00:00Z")
        self.assertTrue(body["contentDetails"]["enableAutoStart"])
        self.assertTrue(body["contentDetails"]["enableAutoStop"])
        bind = self.platform._request.call_args_list[2]
        self.assertEqual(bind.kwargs["params"]["streamId"], "stream-1")

    def test_test_card_is_unlisted(self):
        self.assertEqual(self.platform._privacy(self.template, True), "unlisted")

    def test_live_is_read_not_triggered(self):
        self.platform._request = mock.Mock(side_effect=[
            {"items": [{"id": "v", "snippet": {"scheduledStartTime": "2026-11-29T07:00:00Z"},
                        "status": {"lifeCycleStatus": "live"},
                        "contentDetails": {"boundStreamId": "s",
                                           "monitorStream": {"enableMonitorStream": True}}}]},
            {"items": [{"status": {"streamStatus": "active"}}]},
            {"items": [{"status": {"uploadStatus": "processed"}}]},
        ])
        state = self.platform.get_broadcast("v")
        self.assertTrue(state.live)
        for call in self.platform._request.call_args_list:
            self.assertNotIn("transition", call.args[1])
```

- [ ] **Step 2: Запустить тесты**

Run: `python -m unittest tests.test_youtube_live -v`
Expected: модуль отсутствует.

- [ ] **Step 3: Реализовать адаптер**

```python
import datetime
import os

import requests

from streamplanner_core import BroadcastInfo, BroadcastState
from youtube_oauth import YouTubeOAuth

API = "https://www.googleapis.com/youtube/v3/"


def utc_iso(when):
    return when.astimezone(datetime.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class YouTubePlatform:
    name = "youtube"

    def __init__(self, oauth=None):
        self.oauth = oauth or YouTubeOAuth()
        self.http = requests.Session()

    def _request(self, method, path, *, params=None, json_body=None, retry=True):
        response = self.http.request(
            method, API + path, params=params, json=json_body,
            headers={"Authorization": "Bearer " + self.oauth.access_token()}, timeout=60,
        )
        if response.status_code == 401 and retry:
            self.oauth.invalidate()
            return self._request(method, path, params=params, json_body=json_body, retry=False)
        if not response.ok:
            raise RuntimeError("YouTube API HTTP %d: %s" % (response.status_code, response.text[:300]))
        return response.json() if response.content else {}

    def _privacy(self, template, test):
        return "unlisted" if test else template["common"].get("access", "public")

    def _find_upcoming(self, title, when):
        data = self._request("GET", "liveBroadcasts", params={
            "part": "id,snippet,status", "broadcastStatus": "upcoming",
            "broadcastType": "event", "maxResults": 50,
        })
        matches = [item for item in data.get("items", [])
                   if item["snippet"].get("title") == title
                   and item["snippet"].get("scheduledStartTime")
                   and abs(datetime.datetime.fromisoformat(
                       item["snippet"]["scheduledStartTime"].replace("Z", "+00:00")
                   ).timestamp() - when.timestamp()) <= 60]
        if len(matches) > 1:
            raise RuntimeError("YouTube: несколько карточек на то же название и время")
        return matches[0] if matches else None

    def ensure_broadcast(self, template, when, *, test):
        title = template["common"]["title"]
        existing = self._find_upcoming(title, when)
        if existing:
            return BroadcastInfo(self.name, existing["id"],
                "https://studio.youtube.com/video/%s/livestreaming" % existing["id"], False)
        settings = template["youtube"]
        if not settings.get("stream_id"):
            raise RuntimeError("YouTube: в шаблоне не задан постоянный liveStream")
        body = {
            "snippet": {"title": title, "description": template["common"].get("description", ""),
                        "scheduledStartTime": utc_iso(when),
                        "categoryId": settings.get("category_id", "")},
            "status": {"privacyStatus": self._privacy(template, test),
                       "selfDeclaredMadeForKids": settings.get("self_declared_made_for_kids", False)},
            "contentDetails": {
                "monitorStream": {"enableMonitorStream": settings.get("monitor_stream", True),
                                  "broadcastStreamDelayMs": 0},
                "enableAutoStart": settings.get("auto_start", False),
                "enableAutoStop": settings.get("auto_stop", True),
                "recordFromStart": settings.get("record_from_start", True),
                "enableDvr": settings.get("enable_dvr", True),
                "enableEmbed": settings.get("enable_embed", True),
                "projection": settings.get("projection", "rectangular"),
            },
        }
        created = self._request("POST", "liveBroadcasts", params={
            "part": "id,snippet,status,contentDetails"}, json_body=body)
        video_id = created["id"]
        self._request("POST", "liveBroadcasts/bind", params={
            "part": "id,contentDetails", "id": video_id, "streamId": settings["stream_id"]})
        self._update_video_metadata(video_id, template)
        cover = template["common"].get("cover", "")
        if cover and os.path.exists(cover):
            _upload_thumbnail(video_id, cover, self.oauth, self.http)
        verified = self._request("GET", "liveBroadcasts", params={
            "part": "id,snippet,status,contentDetails", "id": video_id})["items"][0]
        if verified["contentDetails"].get("boundStreamId") != settings["stream_id"]:
            raise RuntimeError("YouTube: постоянный поток не привязан")
        if verified["snippet"].get("scheduledStartTime") != utc_iso(when):
            raise RuntimeError("YouTube: сохранено неверное время")
        return BroadcastInfo(self.name, video_id,
            "https://studio.youtube.com/video/%s/livestreaming" % video_id, True)

    def _update_video_metadata(self, video_id, template):
        settings = template["youtube"]
        body = {"id": video_id, "snippet": {
            "title": template["common"]["title"],
            "description": template["common"].get("description", ""),
            "categoryId": settings.get("category_id", ""),
            "tags": settings.get("tags", []),
        }}
        self._request("PUT", "videos", params={"part": "snippet"}, json_body=body)

    def get_broadcast(self, broadcast_id):
        item = self._request("GET", "liveBroadcasts", params={
            "part": "id,snippet,status,contentDetails", "id": broadcast_id})["items"][0]
        stream_id = item["contentDetails"].get("boundStreamId", "")
        stream = self._request("GET", "liveStreams", params={
            "part": "id,status", "id": stream_id})
        video = self._request("GET", "videos", params={
            "part": "id,status", "id": broadcast_id})["items"][0]
        lifecycle = item["status"].get("lifeCycleStatus")
        active = bool(stream.get("items")) and stream["items"][0]["status"].get("streamStatus") == "active"
        monitor = item["contentDetails"].get("monitorStream", {}).get("enableMonitorStream", False)
        complete = lifecycle == "complete"
        processed = video.get("status", {}).get("uploadStatus") == "processed"
        scheduled = item["snippet"].get("scheduledStartTime")
        return BroadcastState(
            broadcast_id,
            datetime.datetime.fromisoformat(scheduled.replace("Z", "+00:00")) if scheduled else None,
            bool(monitor and active and lifecycle in ("ready", "testing")),
            lifecycle in ("live", "liveStarting"), complete,
            "https://youtu.be/" + broadcast_id if complete and processed else None,
        )

    def delete_broadcast(self, broadcast_id):
        self._request("DELETE", "liveBroadcasts", params={"id": broadcast_id})

    def export_settings(self, source_id):
        item = self._request("GET", "liveBroadcasts", params={
            "part": "id,snippet,status,contentDetails", "id": source_id})["items"][0]
        video = self._request("GET", "videos", params={
            "part": "snippet,status,contentDetails", "id": source_id})["items"][0]
        details = item["contentDetails"]
        thumbnails = video["snippet"].get("thumbnails", {})
        cover = thumbnails.get("maxres") or thumbnails.get("high") or {}
        return {
            "common": {"title": item["snippet"].get("title", ""),
                       "description": item["snippet"].get("description", ""),
                       "cover_url": cover.get("url", ""),
                       "access": item["status"].get("privacyStatus", "public")},
            "platform": {
                "stream_id": details.get("boundStreamId", ""),
                "category_id": video["snippet"].get("categoryId", ""),
                "tags": video["snippet"].get("tags", []),
                "auto_start": False, "auto_stop": True,
                "monitor_stream": details.get("monitorStream", {}).get("enableMonitorStream", True),
                "record_from_start": details.get("recordFromStart", True),
                "enable_dvr": details.get("enableDvr", True),
                "enable_embed": details.get("enableEmbed", True),
                "projection": details.get("projection", "rectangular"),
                "self_declared_made_for_kids": item["status"].get("selfDeclaredMadeForKids", False),
            },
        }


def _upload_thumbnail(video_id, cover_path, oauth, http):
    with open(cover_path, "rb") as image:
        response = http.post(
            "https://www.googleapis.com/upload/youtube/v3/thumbnails.set",
            params={"videoId": video_id, "uploadType": "media"},
            data=image,
            headers={"Authorization": "Bearer " + oauth.access_token(),
                     "Content-Type": "image/jpeg"},
            timeout=120,
        )
    if not response.ok:
        raise RuntimeError("YouTube: не удалось загрузить обложку (HTTP %d)" % response.status_code)
```

До боевого создания загрузка обложки проверяется на скрытой карточке и повторным чтением `videos.list part=snippet`.

- [ ] **Step 4: Прогнать тесты адаптера**

Run: `python -m unittest tests.test_youtube_live -v`
Expected: 3 теста, `OK`; сетевых вызовов нет.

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

### Task 9: Минимальное окно

**Files:**
- Modify: `scripts/streamplanner_app.py`
- Test: `tests/test_app.py`

**Interfaces:**
- Команда приложения: `[sys.executable, "streamplanner_setup.py", "create", "--template", template_id, "--when", "YYYY-MM-DD HH:MM"]`.

- [ ] **Step 1: Написать тест команды и значений по умолчанию**

```python
import datetime
import unittest
from streamplanner_app import build_create_command, initial_values


class TestApp(unittest.TestCase):
    def test_command_uses_selected_template(self):
        command = build_create_command("special", datetime.datetime(2026, 11, 30, 18, 30))
        self.assertEqual(command[-5:], ["create", "--template", "special", "--when", "2026-11-30 18:30"])
        self.assertNotIn("--schedule-golive", command)

    def test_last_template_is_used(self):
        config = {"templates": [{"id": "sunday", "name": "Воскресное",
                                  "common": {"start_time": "10:00"}},
                                 {"id": "special", "name": "Особое",
                                  "common": {"start_time": "18:30"}}]}
        values = initial_values(config, {"last_template": "special"})
        self.assertEqual(values["template_id"], "special")
        self.assertEqual(values["time"], "18:30")
        self.assertRegex(values["date"], r"^\d{2}\.\d{2}\.\d{4}$")
```

- [ ] **Step 2: Запустить тест**

Run: `python -m unittest tests.test_app -v`
Expected: функции отсутствуют.

- [ ] **Step 3: Заменить окно минимальной реализацией**

Оставить `ttk.Combobox` шаблонов, два `ttk.Entry`, `ttk.Button` и `tk.Text`. При инициализации только читать конфиг и state, не вызывать `refresh`, платформенные API или OBS. Worker выполняет команду создания и возвращает stdout в журнал. После завершения кнопка разблокируется; автоматического обновления карточек нет.

Реализовать чистые функции:

```python
import datetime
import sys


def build_create_command(template_id, when):
    return [sys.executable, "streamplanner_setup.py", "create",
            "--template", template_id, "--when", when.strftime("%Y-%m-%d %H:%M")]


def initial_values(config, state):
    selected = state.get("last_template", config["templates"][0]["id"])
    template = next(item for item in config["templates"] if item["id"] == selected)
    last = state.get("last_when")
    when = datetime.datetime.fromisoformat(last) if last else next_sunday(template["common"]["start_time"])
    return {"template_id": selected, "date": when.strftime("%d.%m.%Y"),
            "time": when.strftime("%H:%M")}
```

Удалить `find_cards`, `obs_keys`, `scheduled_golive`, `run_golive_now`, `run_test`, `run_start`, `run_stop`, `open_links`, `refresh` и связанные виджеты.

- [ ] **Step 4: Прогнать тесты окна и статическую проверку**

Run: `python -m unittest tests.test_app -v`
Expected: 2 теста, `OK`.

Run: `python -m py_compile scripts/streamplanner_app.py scripts/streamplanner_setup.py`
Expected: код 0.

### Task 10: Отдельная диагностика нативного жизненного цикла

**Files:**
- Create: `scripts/streamplanner_check.py`
- Test: `tests/test_native_check.py`
- Uses: `scripts/obs_stream.py` только здесь

**Interfaces:**
- `python scripts/streamplanner_check.py --template sunday --when "YYYY-MM-DD HH:MM"`.
- `run_native_check(platforms, template, when, obs, wait=wait_for)`: создаёт скрытые карточки, не вызывает переходы и проверяет полный цикл.

- [ ] **Step 1: Написать тест запрета API-переходов и очистки**

```python
import datetime
import unittest
from unittest import mock
from streamplanner_check import run_native_check
from streamplanner_core import BroadcastInfo


class TestNativeCheck(unittest.TestCase):
    def test_no_manual_transition_and_cleanup_on_early_live(self):
        platform = mock.Mock()
        platform.name = "youtube"
        platform.ensure_broadcast.return_value = BroadcastInfo("youtube", "id-1", "admin", True)
        platform.get_broadcast.return_value = mock.Mock(preview=True, live=True,
                                                        finished=False, recording_url=None)
        obs = mock.Mock()
        wait = mock.Mock()
        template = {"id": "sunday", "common": {"title": "T"}, "youtube": {},
                    "vk": {}, "rutube": {}}
        with self.assertRaisesRegex(RuntimeError, "раньше расписания"):
            run_native_check({"youtube": platform}, template,
                             datetime.datetime(2026, 11, 29, 10, 0), obs, wait=wait)
        platform.ensure_broadcast.assert_called_once()
        platform.delete_broadcast.assert_called_once_with("id-1")
        platform.start_broadcast.assert_not_called()
        platform.stop_broadcast.assert_not_called()
```

- [ ] **Step 2: Запустить тест**

Run: `python -m unittest tests.test_native_check -v`
Expected: модуль отсутствует.

- [ ] **Step 3: Реализовать диагностику**

```python
import datetime
import time


def wait_for(read, predicate, timeout, interval=10):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        last = read()
        if predicate(last):
            return last
        time.sleep(interval)
    raise RuntimeError("Таймаут ожидания; последнее состояние: %r" % (last,))


def run_native_check(platforms, template, when, obs, wait=wait_for):
    created = {}

    def read_states():
        return {name: platform.get_broadcast(info.broadcast_id)
                for name, platform in platforms.items()
                for info in (created[name],)}

    def read_before_schedule():
        states = read_states()
        for name, state in states.items():
            if state.live:
                raise RuntimeError(name + ": эфир начался раньше расписания")
            if not state.preview:
                raise RuntimeError(name + ": предпросмотр не работает")
        return states

    try:
        for name, platform in platforms.items():
            created[name] = platform.ensure_broadcast(template, when, test=True)
        obs.start_test_stream()
        read_before_schedule()
        remaining = max(0, (when - datetime.datetime.now()).total_seconds())
        wait(read_before_schedule,
             lambda states: datetime.datetime.now() >= when, remaining + 1, 10)
        wait(read_states, lambda states: all(state.live for state in states.values()), 120, 5)
        obs.stop_test_stream()
        for name, platform in platforms.items():
            info = created[name]
            wait(lambda p=platform, i=info: p.get_broadcast(i.broadcast_id),
                 lambda state: state.finished, 900, 30)
            wait(lambda p=platform, i=info: p.get_broadcast(i.broadcast_id),
                 lambda state: bool(state.recording_url), 3600, 60)
    finally:
        obs.restore_after_test()
        for name, info in created.items():
            platforms[name].delete_broadcast(info.broadcast_id)
```

CLI выставляет нативные флаги в копии шаблона перед вызовом. Совместное ожидание не сдвигает площадки друг за другом. До запуска проверяется, что OBS полностью закрыт. Используются только тестовый профиль и тестовые ключи; конфиги делаются резервно и восстанавливаются в `finally`. Рабочий `permkey` не привязывается. Никаких вызовов платформенного перехода нет.

- [ ] **Step 4: Прогнать тест диагностики**

Run: `python -m unittest tests.test_native_check -v`
Expected: PASS, OBS и сеть замоканы.

### Task 11: Скрытая сквозная приёмка на платформах

**Files:**
- Verify only: `streamplanner-config.json`, `scripts/streamplanner_check.py`
- Evidence: вывод состояния без ключей и приватных URL

- [ ] **Step 1: Проверить безопасность перед запуском**

Run: `python -m unittest discover -s tests -v`
Expected: все локальные тесты `OK`.

Run: `python -c "import json; d=json.load(open('streamplanner-config.json',encoding='utf-8')); t=d['templates'][0]; assert t['common']['cover']; assert t['youtube']['stream_id']; assert t['youtube']['auto_stop']; assert t['rutube']['save_stream']; assert t['vk']['wallpost'] and t['vk']['notify'] and t['vk']['record']; print('template ok')"`
Expected: `template ok`.

Убедиться, что рабочий эфир завершён и OBS закрыт. Получить отдельное подтверждение пользователя на скрытый поток. Не запускать проверку во время боевого OBS.

- [ ] **Step 2: Проверить создание без потока и идемпотентность**

Run: `python scripts/streamplanner_setup.py create --template sunday --when "2026-11-29 10:00" --test`
Затем повторить ту же команду.

Expected: обе команды возвращают одинаковые ID; вторая сообщает `created=false`; ни OBS, ни существующие карточки не изменяются. Карточки имеют доступ по ссылке для диагностики, а не публичный боевой анонс.

- [ ] **Step 3: Проверить нативный запуск и завершение**

Run: `python scripts/streamplanner_check.py --template sunday --when "2026-11-29 10:00"`

Expected:
- до времени: `preview=true`, `live=false` на всех площадках;
- после времени: `live=true` без `transition`, `start_stream`, `go_live` и планировщика;
- после остановки тестового OBS: `finished=true` не позднее 15 минут;
- после обработки: `recording_url` присутствует; URL не печатается;
- тестовые карточки удалены, OBS и его конфиги восстановлены.

Если любая площадка запускается раньше, не запускается или не завершается нативно, записать её нормализованные состояния и время в `docs/SESSION-HANDOFF.md`, остановить внедрение новой схемы для этой площадки. Fallback не добавлять; старую рабочую схему не удалять.

- [ ] **Step 4: Включить проверенные нативные параметры**

Для YouTube и RUTUBE выставить `auto_start=true` только при успешном пункте 3. Для VK сохранить проверенные `planned_at`/preview/native fields. Повторить локальные тесты.

Expected: основной сценарий содержит только API-создание, а платформенный автозапуск подтверждён фактически.

### Task 12: Удаление старой схемы и документация

**Files:**
- Delete after native acceptance: `apps-script/Code.gs`, `apps-script/appsscript.json`
- Delete after native acceptance: `scripts/youtube_go_live.py`, `scripts/streamplanner_golive.py`, `scripts/streamplanner_morning.py`
- Delete after native acceptance: `cmd/run-youtube-go-live.cmd`, `cmd/run-streamplanner-golive.cmd`, `cmd/streamplanner-morning.cmd`
- Modify: `AGENTS.md`, `docs/SUNDAY-RUNBOOK.md`, `docs/SESSION-HANDOFF.md`
- Test: все `tests/`

- [ ] **Step 1: Найти оставшиеся ссылки на старую схему**

Run: `python -c "from pathlib import Path; terms=('streamplanner_golive','youtube_go_live','streamplanner_morning','Apps Script','schedule-golive'); [print(p, i, line.strip()) for p in Path('.').rglob('*') if p.is_file() and p.suffix in ('.py','.cmd','.md','.json','.gs') for i,line in enumerate(p.read_text(encoding='utf-8',errors='ignore').splitlines(),1) if any(t in line for t in terms)]"`
Expected: ссылки остаются только в исторических планах/спецификациях либо удаляются вместе со старыми файлами.

- [ ] **Step 2: Удалить старую схему после успешной нативной приёмки**

Удалить перечисленные файлы. `obs_stream.py` оставить только для `streamplanner_check.py`; `wb.py` оставить для обновления сессий VK/RUTUBE. Не отзывать OAuth, webhook и ключи на платформах без отдельного подтверждения. Удалённый локальный webhook больше не вызывается; облачный Apps Script не активировать и не изменять.

- [ ] **Step 3: Обновить документацию**

В `AGENTS.md` и RUNBOOK зафиксировать: несколько шаблонов, одна кнопка создания, официальный YouTube Data API, нативные старт/стоп, отсутствие fallback и планировщика. В HANDOFF записать фактические результаты по каждой площадке и неперенесённые поля, если экспорт их обнаружил. Секреты и приватные ссылки не включать.

- [ ] **Step 4: Финальная проверка**

Run: `cmd\test.cmd`
Expected: все тесты `OK`.

Run: `python -m py_compile scripts/streamplanner_templates.py scripts/streamplanner_core.py scripts/youtube_oauth.py scripts/youtube_live.py scripts/vk_live.py scripts/rutube_live.py scripts/streamplanner_setup.py scripts/streamplanner_app.py scripts/streamplanner_check.py`
Expected: код 0.

Run: `python -c "from pathlib import Path; files=[Path('scripts/streamplanner_app.py'),Path('scripts/streamplanner_setup.py'),Path('scripts/streamplanner_core.py')]; text='\n'.join(p.read_text(encoding='utf-8') for p in files); forbidden=('StartStream','StopStream','obs-multi-rtmp','schtasks','streamplanner_golive','youtube_go_live'); assert not any(x in text for x in forbidden); print('main path: no OBS, no scheduler, no go-live')"`
Expected: `main path: no OBS, no scheduler, no go-live`.

Проверить пользовательский сценарий: выбрать каждый шаблон, дату и время, создать три карточки, повторить создание, дождаться нативного эфира, остановить поток и увидеть завершённые записи на всех каналах.
