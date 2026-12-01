# -*- coding: utf-8 -*-
"""Адаптер официального YouTube Data API v3 (liveBroadcasts/liveStreams)."""
import datetime
import os
import time

import requests

from streamplanner_core import BroadcastInfo, BroadcastState
from youtube_oauth import YouTubeOAuth

API = "https://www.googleapis.com/youtube/v3/"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _resolve_cover(cover):
    """Относительный путь обложки — от корня проекта, а не от cwd."""
    if cover and not os.path.isabs(cover):
        return os.path.join(ROOT, cover)
    return cover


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
            self._ensure_cover(existing["id"], template["common"].get("cover", ""))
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
        try:
            self._update_video_metadata(video_id, template)
        except RuntimeError as exc:
            # PUT videos периодически отвечает 403 сразу после insert;
            # title/description/category уже заданы при создании — не критично
            print("YouTube: метаданные не обновлены — %s" % str(exc)[:120])
        self._ensure_cover(video_id, template["common"].get("cover", ""))
        verified = self._request("GET", "liveBroadcasts", params={
            "part": "id,snippet,status,contentDetails", "id": video_id})["items"][0]
        if verified["contentDetails"].get("boundStreamId") != settings["stream_id"]:
            raise RuntimeError("YouTube: постоянный поток не привязан")
        if verified["snippet"].get("scheduledStartTime") != utc_iso(when):
            raise RuntimeError("YouTube: сохранено неверное время")
        return BroadcastInfo(self.name, video_id,
            "https://studio.youtube.com/video/%s/livestreaming" % video_id, True)

    def _ensure_cover(self, video_id, cover):
        cover = _resolve_cover(cover)
        if not cover:
            return
        if not os.path.exists(cover):
            raise RuntimeError("YouTube: файл обложки не найден: %s" % cover)
        for attempt in range(3):
            try:
                _upload_thumbnail(video_id, cover, self.oauth, self.http)
                return
            except RuntimeError as exc:
                if attempt == 2:
                    raise RuntimeError("YouTube: обложка не загружена после 3 попыток — %s" % exc)
                print("YouTube: повторная загрузка обложки (%d/3) — %s" % (attempt + 2, exc))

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

    def go_live(self, broadcast_id):
        """Перевод карточки в эфир через официальный Data API v3
        (liveBroadcasts.transition). Контракт перехода и проверки снят с
        рабочего Apps Script webhook (работал 22.11.2026, тот же официальный
        API). Возвращает короткий статус; ошибки — с понятным сообщением.

        Прямой переход возможен только из статуса testing; из ready он
        отклоняется платформой с invalidTransition (проверено репетицией
        28.11). Поэтому из ready сначала переход в testing с ожиданием."""
        item = self._request("GET", "liveBroadcasts", params={
            "part": "id,status,contentDetails", "id": broadcast_id})["items"][0]
        status = item["status"].get("lifeCycleStatus")
        if status in ("live", "liveStarting"):
            return "уже в эфире"
        if status not in ("ready", "testing"):
            raise RuntimeError(
                "YouTube: карточка в статусе %s — переход в эфир невозможен. "
                "Если эфир уже завершён, создайте трансляцию заново." % status)
        stream_id = item["contentDetails"].get("boundStreamId")
        if not stream_id:
            raise RuntimeError(
                "YouTube: к карточке не привязан поток — создайте трансляцию заново.")
        stream = self._request("GET", "liveStreams", params={
            "part": "id,status", "id": stream_id})
        stream_status = (stream.get("items") or [{}])[0].get("status", {}).get(
            "streamStatus", "missing")
        if stream_status != "active":
            raise RuntimeError(
                "YouTube: поток из OBS не активен (статус: %s) — запустите "
                "вещание в OBS и повторите." % stream_status)
        if status == "ready":
            self._request("POST", "liveBroadcasts/transition", params={
                "broadcastStatus": "testing", "id": broadcast_id,
                "part": "id,status"})
            deadline = time.time() + 45
            while time.time() < deadline:
                check = self._request("GET", "liveBroadcasts", params={
                    "part": "id,status", "id": broadcast_id})["items"][0]
                if check["status"].get("lifeCycleStatus") in ("testing", "live", "liveStarting"):
                    break
                time.sleep(3)
            else:
                raise RuntimeError(
                    "YouTube: платформа не перевела карточку в предпросмотр "
                    "(testing) — попробуйте ещё раз через минуту")
        self._request("POST", "liveBroadcasts/transition", params={
            "broadcastStatus": "live", "id": broadcast_id, "part": "id,status"})
        verified = self._request("GET", "liveBroadcasts", params={
            "part": "id,status", "id": broadcast_id})["items"][0]
        final = verified["status"].get("lifeCycleStatus")
        if final not in ("live", "liveStarting", "testing"):
            raise RuntimeError("YouTube: после перехода неожиданный статус: %s" % final)
        return "в эфире"

    def enable_auto_start(self, broadcast_id):
        """Включить автостарт при подаче потока (enableAutoStart). Чтение-
        изменение-запись contentDetails — YouTube заменяет указанные части."""
        item = self._request("GET", "liveBroadcasts", params={
            "part": "id,contentDetails", "id": broadcast_id})["items"][0]
        details = item.get("contentDetails") or {}
        details["enableAutoStart"] = True
        self._request("PUT", "liveBroadcasts", params={"part": "contentDetails"},
                      json_body={"id": broadcast_id, "contentDetails": details})

    def stream_credentials(self, stream_id):
        """rtmp-сервер и ключ постоянного потока (только для диагностики)."""
        item = self._request("GET", "liveStreams", params={
            "part": "id,cdn", "id": stream_id})["items"][0]
        ingestion = item.get("cdn", {}).get("ingestionInfo", {})
        return ingestion.get("ingestionAddress", ""), ingestion.get("streamName", "")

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
            "https://www.googleapis.com/upload/youtube/v3/thumbnails/set",
            params={"videoId": video_id, "uploadType": "media"},
            data=image,
            headers={"Authorization": "Bearer " + oauth.access_token(),
                     "Content-Type": "image/jpeg"},
            timeout=120,
        )
    if not response.ok:
        raise RuntimeError("YouTube: не удалось загрузить обложку (HTTP %d)" % response.status_code)
