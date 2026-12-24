# -*- coding: utf-8 -*-
"""VK Video: создание и запуск временных одноразовых трансляций через внутренний
API vkvideo.ru (разрешение пользователя 20.11.2026). Обложка — официальный
метод через библиотеку vk-api. Секреты хранятся только в
%LOCALAPPDATA%\\StreamPlanner\\vk-session.json и vk-api-token.json.
"""
import argparse
import datetime
import json
import os
import sys
import time
import uuid

import vk_api

import http_api
from streamplanner_core import BroadcastInfo, format_title

SESSION_PATH = os.path.join(
    os.environ.get("LOCALAPPDATA", ""), "StreamPlanner", "vk-session.json"
)
APPSDK = "https://apisdk.live.vkvideo.ru"
OAUTH_URL = APPSDK + "/oauth/vk/token/standalone"
DEFAULT_APP_ID = "53729707"
DEFAULT_SERVER = "rtmp://vsu.mycdn.me/input/"
KNOWN_CHANNELS = {226905947: "channel34480869"}


class VKError(RuntimeError):
    pass


class VKSessionExpired(VKError):
    pass


def _title_data(title):
    return json.dumps(
        [
            {
                "type": "text",
                "content": json.dumps([title, "unstyled", [[None, len(title), 0]]],
                                      separators=(",", ":")),
                "modificator": "",
            },
            {"type": "text", "content": "", "modificator": "BLOCK_END"},
        ],
        separators=(",", ":"),
    )


class VKLive:
    def __init__(self, session_path=SESSION_PATH, http=None):
        self._session_path = session_path
        self._http = http or http_api
        self._renew_attempted = False
        self._loaded = False

    def _ensure_loaded(self):
        if not self._loaded:
            self._load()
            self._loaded = True

    def _load(self):
        if not os.path.exists(self._session_path):
            raise VKSessionExpired(
                "сессия VK не найдена — откройте vkvideo.ru в браузере с расширением Kimi WebBridge и повторите")
        with open(self._session_path, encoding="utf-8") as fh:
            data = json.load(fh)
        self._web_token = data["web_token"]
        self._device_id = data.get("device_id") or str(uuid.uuid4())
        self._app_id = data.get("app_id") or DEFAULT_APP_ID
        self._live_token = data.get("live_token")
        self._live_token_expires = data.get("live_token_expires", 0)

    def reload(self):
        self._live_token = None
        self._live_token_expires = 0
        self._renew_attempted = False
        self._load()

    def _renew_session(self):
        if self._renew_attempted:
            return False
        self._renew_attempted = True
        try:
            capture_tokens(self._session_path)
        except Exception:
            return False
        self.reload()
        return True

    def _oauth(self):
        resp = self._http.request("POST", OAUTH_URL, form={
            "access_token": self._web_token,
            "device_id": self._device_id,
            "device_os": "web",
            "app_id": self._app_id,
        })
        if resp.status_code != 200:
            raise VKSessionExpired("VK: не удалось обменять токен (HTTP %d)" % resp.status_code)
        body = resp.json()
        token = body.get("access_token") or body.get("token")
        if not token:
            raise VKSessionExpired("VK: ответ oauth без токена — выполните capture-tokens")
        self._live_token = token
        with open(self._session_path, encoding="utf-8") as fh:
            data = json.load(fh)
        data["live_token"] = token
        if body.get("expires_in"):
            data["live_token_expires"] = time.time() + int(body["expires_in"])
        with open(self._session_path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)

    def _request(self, method, path, *, data=None, params=None, retry=True):
        self._ensure_loaded()
        if not self._live_token or (
                self._live_token_expires and self._live_token_expires < time.time() + 60):
            try:
                self._oauth()
            except VKSessionExpired:
                if retry and self._renew_session():
                    return self._request(method, path, data=data, params=params, retry=False)
                raise
        resp = self._http.request(
            method, APPSDK + path, form=data, params=params,
            headers={"Authorization": "Bearer " + self._live_token})
        if resp.status_code in (401, 403) and retry:
            self._live_token = None
            try:
                self._oauth()
                return self._request(method, path, data=data, params=params, retry=False)
            except VKSessionExpired:
                if self._renew_session():
                    return self._request(method, path, data=data, params=params, retry=False)
                raise VKSessionExpired("VK: сессия недействительна — выполните capture-tokens")
        if not resp.ok:
            raise VKError("VK %s %s: HTTP %d %s" % (method, path, resp.status_code, resp.text[:200]))
        return resp.json() if resp.body else {}

    def channel_id(self, group_id):
        if group_id in KNOWN_CHANNELS:
            return KNOWN_CHANNELS[group_id]
        data = self._request("GET", "/v1/user/managed_channel/",
                             params={"state_by_default_slot": "true"})
        for item in (data if isinstance(data, list) else data.get("results") or []):
            vk_group = (item.get("vk_group_id") or item.get("group_id")
                        or (item.get("vk") or {}).get("group_id"))
            if int(vk_group) == int(group_id):
                cid = item.get("id") or item.get("channel_id")
                KNOWN_CHANNELS[group_id] = cid
                return cid
        raise VKError("VK: канал для группы %s не найден" % group_id)

    def create_stream(self, group_id, title, when_local, description=""):
        channel = self.channel_id(group_id)
        payload = {
            "vk_group_id": str(group_id),
            "vk_additional_url": "",
            "title_data": _title_data(title),
            "name": "",
            "vk_permissions": "public",
            "is_vk_wallpost_create": "true",
            "is_vk_notify_followers": "true",
            "is_playback_disabled": "false",
            "is_should_record": "true",
            "use_stream_preview_mode": "true",
            "is_chat_disabled": "false",
            "is_temporary": "true",
            "planned_at": str(int(when_local.timestamp())),
            "vk_description": description,
        }
        created = self._request("POST", "/v1/channel/manage/vk/stream/", data=payload)
        data = created.get("data", created)
        return ("sl_%s" % data["streamSlot"]["id"], channel,
                data["video"]["vkVideoId"], self.stream_credentials(data))

    def get_stream(self, channel, slot):
        return self._request("GET", "/v1/channel/%s/manage/vk/stream/%s" % (channel, slot))

    def update_stream(self, channel, slot, **fields):
        return self._request(
            "PUT", "/v1/channel/%s/manage/vk/stream/%s" % (channel, slot), data=fields)

    def go_live(self, channel, slot):
        self.update_stream(channel, slot, use_stream_preview_mode="false")

    @staticmethod
    def stream_credentials(stream):
        creds = stream.get("data", stream).get("credentials") or {}
        key = creds.get("streamKey")
        if not key:
            raise VKError("VK: у карточки нет ключа потока")
        return creds.get("streamServer") or DEFAULT_SERVER, key

    def set_thumbnail(self, group_id, video_id, image_path):
        """Обложка видео через готовый метод vk-api (getThumbUploadUrl +
        upload + saveUploadedThumb)."""
        self._ensure_loaded()
        token_path = os.path.join(os.path.dirname(self._session_path), "vk-api-token.json")
        with open(token_path, encoding="utf-8") as fh:
            token = json.load(fh)["token"]
        api = vk_api.VkApi(token=token, api_version="5.199").get_api()
        return vk_api.VkUpload(api).thumb_video(
            image_path, owner_id=-abs(group_id), video_id=int(video_id))


def _vk_admin_url(video_id):
    return ("https://cabinet.vkvideo.ru/dashboard/"
            "?section=video_video_analytics&vid=%s" % video_id)


class VKPlatform:
    name = "vk"

    def __init__(self, client=None):
        self.client = client or VKLive()
        self._keys = {}

    def create_broadcast(self, template, when):
        group_id = int(template["vk"]["group_id"])
        slot, channel, video_id, credentials = self.client.create_stream(
            group_id, format_title(template, when), when,
            description=template["common"].get("description", ""))
        self._keys["%s/%s" % (channel, slot)] = credentials
        cover = template["common"].get("cover", "")
        if cover and not os.path.isabs(cover):
            cover = os.path.join(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__))), cover)
        if video_id and cover and os.path.exists(cover):
            for _ in range(2):
                try:
                    self.client.set_thumbnail(group_id, video_id, cover)
                    break
                except Exception as exc:  # noqa: BLE001 — обложка не блокирует карточку
                    print("VK: предупреждение — обложка не установлена (%s)" % str(exc)[:120])
        return BroadcastInfo(self.name, "%s/%s" % (channel, slot),
                             _vk_admin_url(video_id) if video_id else
                             "https://vkvideo.ru/@mro_tskhwe/lives", True)

    def credentials(self, broadcast_id):
        if broadcast_id in self._keys:
            return self._keys[broadcast_id]
        channel, slot = broadcast_id.split("/", 1)
        return self.client.stream_credentials(self.client.get_stream(channel, slot))

    def go_live(self, broadcast_id):
        channel, slot = broadcast_id.split("/", 1)
        self.client.go_live(channel, slot)


def capture_tokens(session_path=SESSION_PATH):
    """Получить свежий web-токен vkvideo.ru из браузера через Kimi WebBridge."""
    import wb

    wb.ensure_daemon()
    try:
        tabs = wb.call("list_browser_tabs").get("tabs", [])
        connected = True
    except Exception:
        tabs = []
        connected = False
    vk_tabs = [t for t in tabs if "vkvideo.ru" in t.get("url", "")]
    if vk_tabs:
        wb.call("attach_tab", {"tabId": vk_tabs[0]["tabId"]})
        time.sleep(1)
    else:
        if not connected:
            wb.ensure_browser()
        wb.navigate("https://vkvideo.ru/", new_tab=True)
        time.sleep(8)
    raw = wb.evaluate(r'''(async () => {
      const r = await fetch('/al_video.php?act=web_token', {
        method: 'POST',
        headers: {'Content-Type': 'application/x-www-form-urlencoded'},
        body: 'version=1&app_id=53729707'
      });
      const j = await r.json();
      const el = Array.isArray(j) ? j[0] : j;
      if (!el || !el.access_token) return null;
      return JSON.stringify({token: el.access_token});
    })()''')
    if not raw:
        raise VKError("не удалось получить токен vkvideo.ru — войдите в аккаунт в браузере")
    data = json.loads(raw)
    payload = {"web_token": data["token"], "device_id": str(uuid.uuid4()),
               "app_id": DEFAULT_APP_ID, "captured_at": time.time()}
    os.makedirs(os.path.dirname(session_path), exist_ok=True)
    with open(session_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=1)
    print("сессия VK сохранена")


def main():
    parser = argparse.ArgumentParser(description="VK Video live API")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("capture-tokens", help="обновить токен из браузера через WebBridge")
    sub.add_parser("channels", help="список управляемых каналов")
    args = parser.parse_args()
    if args.cmd == "capture-tokens":
        capture_tokens()
        return 0
    print(json.dumps(VKLive()._request("GET", "/v1/user/managed_channel/"), ensure_ascii=False)[:2000])
    return 0


if __name__ == "__main__":
    sys.exit(main())
