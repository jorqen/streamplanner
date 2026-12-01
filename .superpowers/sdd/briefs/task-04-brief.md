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
