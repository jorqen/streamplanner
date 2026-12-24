# -*- coding: utf-8 -*-
"""Адаптер официального YouTube Data API v3 (liveBroadcasts/liveStreams)."""
import datetime
import os
import time

import http_api
from streamplanner_core import BroadcastInfo, format_title
from youtube_oauth import YouTubeOAuth

API = "https://www.googleapis.com/youtube/v3/"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def utc_iso(when):
    return when.astimezone(datetime.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


class YouTubePlatform:
    name = "youtube"

    def __init__(self, oauth=None, http=None):
        self.oauth = oauth or YouTubeOAuth()
        self._http = http or http_api

    def _request(self, method, path, *, params=None, json_body=None, retry=True):
        resp = self._http.request(
            method, API + path, params=params, json_body=json_body,
            headers={"Authorization": "Bearer " + self.oauth.access_token()})
        if resp.status_code == 401 and retry:
            self.oauth.invalidate()
            return self._request(method, path, params=params, json_body=json_body, retry=False)
        if not resp.ok:
            raise RuntimeError("YouTube API HTTP %d: %s" % (resp.status_code, resp.text[:300]))
        return resp.json() if resp.body else {}

    def create_broadcast(self, template, when):
        common = template["common"]
        settings = template["youtube"]
        stream_id = settings["stream_id"]
        self._stream_id = stream_id
        body = {
            "snippet": {"title": format_title(template, when),
                        "description": common.get("description", ""),
                        "scheduledStartTime": utc_iso(when),
                        "categoryId": settings.get("category_id", "22")},
            "status": {"privacyStatus": common.get("access", "public"),
                       "selfDeclaredMadeForKids": False},
            "contentDetails": {
                "monitorStream": {"enableMonitorStream": True, "broadcastStreamDelayMs": 0},
                "enableAutoStart": False,
                "enableAutoStop": False,
                "recordFromStart": True,
                "enableDvr": True,
            },
        }
        created = self._request("POST", "liveBroadcasts", params={
            "part": "id,snippet,status,contentDetails"}, json_body=body)
        video_id = created["id"]
        self._request("POST", "liveBroadcasts/bind", params={
            "part": "id,contentDetails", "id": video_id, "streamId": stream_id})
        cover = common.get("cover", "")
        if cover and not os.path.isabs(cover):
            cover = os.path.join(ROOT, cover)
        if cover and os.path.exists(cover):
            for _ in range(2):
                try:
                    resp = self._http.request(
                        "POST", "https://www.googleapis.com/upload/youtube/v3/thumbnails/set",
                        params={"videoId": video_id, "uploadType": "media"},
                        headers={"Authorization": "Bearer " + self.oauth.access_token(),
                                 "Content-Type": "image/jpeg"},
                        raw_path=cover)
                    if resp.ok:
                        break
                    print("YouTube: предупреждение — обложка не установлена (HTTP %d)" % resp.status_code)
                except Exception as exc:  # noqa: BLE001 — обложка не блокирует карточку
                    print("YouTube: предупреждение — обложка не установлена (%s)" % str(exc)[:120])
        return BroadcastInfo(self.name, video_id,
                             "https://studio.youtube.com/video/%s/livestreaming" % video_id, True)

    def credentials(self, broadcast_id, stream_id=None):
        stream_id = stream_id or getattr(self, "_stream_id", None)
        if not stream_id:
            import streamplanner_templates
            template = streamplanner_templates.load_config()["templates"][0]
            stream_id = template["youtube"]["stream_id"]
        stream = self._request("GET", "liveStreams", params={
            "part": "id,cdn", "id": stream_id})["items"][0]
        info = stream.get("cdn", {}).get("ingestionInfo", {})
        return info.get("ingestionAddress", ""), info.get("streamName", "")

    def go_live(self, broadcast_id):
        item = self._request("GET", "liveBroadcasts", params={
            "part": "id,status", "id": broadcast_id})["items"][0]
        status = item["status"].get("lifeCycleStatus")
        if status in ("live", "liveStarting"):
            return
        if status == "ready":
            resp = self._request("POST", "liveBroadcasts/transition", params={
                "broadcastStatus": "testing", "id": broadcast_id, "part": "id,status"})
            for _ in range(3):
                if resp.get("status", {}).get("lifeCycleStatus") in ("testing", "live", "liveStarting"):
                    break
                time.sleep(2)
                resp = self._request("GET", "liveBroadcasts", params={
                    "part": "id,status", "id": broadcast_id})["items"][0]
            else:
                raise RuntimeError("YouTube: карточка не перешла в предпросмотр (testing)")
        elif status != "testing":
            raise RuntimeError("YouTube: карточка в статусе %s — запуск эфира невозможен" % status)
        self._request("POST", "liveBroadcasts/transition", params={
            "broadcastStatus": "live", "id": broadcast_id, "part": "id,status"})
