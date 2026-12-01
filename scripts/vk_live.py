# -*- coding: utf-8 -*-
"""VK Video (vkvideo.ru): создание и управление запланированными трансляциями.

VK закрыл выдачу standalone-приложений для VK API (новые приложения — только
через VK ID и не дают токен api.vk.com; метод video.startStreaming для
сторонних токенов недоступен — проверено 20.11.2026). По разрешению
пользователя используем внутренний API платформы live.vkvideo.ru, контракт
снят с живого мастера создания трансляций (20.11.2026):

  обмен токена:  POST apisdk.live.vkvideo.ru/oauth/vk/token/standalone
                 (access_token из localStorage vkvideo.ru + device_id;
                 ответ содержит access_token на 30 дней + refresh_token)
  создание:      POST /v1/channel/manage/vk/stream/  (form, planned_at=unix)
  данные/ключ:   GET  /v1/channel/{channel}/manage/vk/stream/{slot}
  удаление:      DELETE /v1/channel/{channel}/manage/vk/stream/{slot}

Сроки жизни токенов (проверено 22.11.2026): web-токен al_video.php ~15 минут
(нужен только для обмена), live-токен apisdk — 30 дней, официальный
пользовательский токен vk-api-token.json — бессрочный (offline). Штатная
работа не требует переусложнённого обслуживания: раз в ~месяц, когда
live-токен истечёт, выполняется одна команда
«python vk_live.py capture-tokens» (демон Kimi WebBridge + Chrome с входом
в vkvideo.ru); всё остальное обновляется само.

Секреты хранятся в %%LOCALAPPDATA%%\\StreamPlanner\\vk-session.json и никуда
не логируются.
"""
import argparse
import datetime
import json
import os
import sys
import time
import uuid

import requests

from streamplanner_core import BroadcastInfo, BroadcastState

SESSION_PATH = os.path.join(
    os.environ.get("LOCALAPPDATA", ""), "StreamPlanner", "vk-session.json"
)
APPSDK = "https://apisdk.live.vkvideo.ru"
OAUTH_URL = APPSDK + "/oauth/vk/token/standalone"
DEFAULT_APP_ID = "53729707"  # vkvideo.ru web
DEFAULT_SERVER = "rtmp://vsu.mycdn.me/input/"

# vk group id (церковь) -> channel id платформы; уточняется через /v1/user/managed_channel/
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
                "content": json.dumps([title, "unstyled", [[None, 7, 0]]], separators=(",", ":")),
                "modificator": "",
            },
            {"type": "text", "content": "", "modificator": "BLOCK_END"},
        ],
        separators=(",", ":"),
    )


class VKLive:
    def __init__(self, session_path=SESSION_PATH):
        if not os.path.exists(session_path):
            raise VKSessionExpired(
                "сессия VK не найдена: %s — выполните: python vk_live.py capture-tokens"
                % session_path
            )
        with open(session_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        self._session_path = session_path
        self._web_token = data["web_token"]
        self._device_id = data.get("device_id") or str(uuid.uuid4())
        self._app_id = data.get("app_id") or DEFAULT_APP_ID
        self._http = requests.Session()
        self._http.headers["User-Agent"] = (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        )
        self._live_token = data.get("live_token")
        self._live_token_age = data.get("live_token_age", 0)
        # срок жизни live-токена (30 дней от ответа обмена); 0 — сессия
        # старого формата без записанного срока
        self._live_token_expires = data.get("live_token_expires", 0)
        # авто-перезахват через браузер — не более одной попытки на экземпляр
        self._renew_attempted = False
        self._save_device_id()

    def _save_device_id(self):
        with open(self._session_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        data["device_id"] = self._device_id
        with open(self._session_path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)

    def reload(self):
        """Перечитать сессию с диска (после capture-tokens внешним вызовом).
        live-токен сбрасывается — следующий вызов обменяет его заново."""
        with open(self._session_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        self._web_token = data["web_token"]
        self._live_token = None
        self._live_token_age = 0
        self._live_token_expires = 0
        self._video_token_cache = None
        self._refresh_attempted = False

    def _renew_session(self):
        """Автоматический перезахват токенов через браузер пользователя
        (WebBridge + Chrome с входом в vkvideo.ru). Возвращает True при
        успехе; повторно не пытается."""
        if self._renew_attempted:
            return False
        self._renew_attempted = True
        try:
            capture_tokens()
        except Exception:
            return False
        self.reload()
        return True

    # ---------------------------------------------------------------- auth

    def _oauth(self):
        """Обмен web-токена vkvideo.ru на токен платформы apisdk.live."""
        response = self._http.post(
            OAUTH_URL,
            data={
                "access_token": self._web_token,
                "device_id": self._device_id,
                "device_os": "web",
                "app_id": self._app_id,
            },
            timeout=30,
        )
        if response.status_code != 200:
            raise VKSessionExpired(
                "VK: не удалось обменять токен (HTTP %s). Web-токен живёт ~15 минут; "
                "live-токен после обмена — 30 дней, поэтому перезахват нужен редко "
                "(примерно раз в месяц). Обновите: python vk_live.py capture-tokens"
                % response.status_code
            )
        body = response.json()
        token = body.get("access_token") or body.get("token")
        if not token:
            raise VKSessionExpired(
                "VK: ответ oauth без токена — обновите: python vk_live.py capture-tokens"
            )
        self._live_token = token
        with open(self._session_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        data["live_token"] = token
        data["live_token_age"] = time.time()
        expires_in = int(body.get("expires_in") or 0)
        if expires_in:
            data["live_token_expires"] = time.time() + expires_in
        if body.get("refresh_token"):
            data["refresh_token"] = body["refresh_token"]
        with open(self._session_path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)

    def _headers(self):
        return {"Authorization": "Bearer " + (self._live_token or "")}

    def _request(self, method, path, *, data=None, params=None, retry=True):
        url = APPSDK + path if path.startswith("/") else path
        # Live-токен apisdk живёт 30 дней (expires_in в ответе обмена) —
        # это максимум платформы, refresh-grant не поддерживается (400,
        # проверено 28.11.2026). Web-токен al_video.php живёт ~15 минут и
        # нужен только для обмена; пока live-токен валиден, web-токен не
        # трогаем. При истечении live-токена сначала повторный обмен, при
        # мёртвом web-токене — автоматический перезахват через браузер
        # (если Chrome с входом в vkvideo.ru доступен), иначе — явная
        # ошибка с командой ручного перезахвата (раз в ~месяц).
        try:
            if not self._live_token or (
                    self._live_token_expires
                    and self._live_token_expires < time.time() + 60):
                self._oauth()
        except VKSessionExpired:
            if retry and self._renew_session():
                return self._request(method, path, data=data, params=params,
                                     retry=False)
            raise
        response = self._http.request(
            method, url, data=data, params=params, headers=self._headers(), timeout=60
        )
        if response.status_code in (401, 403):
            if retry:
                self._live_token = None
                try:
                    self._oauth()
                except VKSessionExpired:
                    if self._renew_session():
                        return self._request(method, path, data=data,
                                             params=params, retry=False)
                    raise
                return self._request(method, path, data=data, params=params,
                                     retry=False)
            raise VKSessionExpired(
                "VK: сессия недействительна — выполните: python vk_live.py capture-tokens"
            )
        if not response.ok:
            raise VKError("VK %s %s: HTTP %s %s" % (
                method, path, response.status_code, response.text[:200]))
        if not response.content:
            return {}
        try:
            return response.json()
        except ValueError:
            raise VKError("VK %s %s: некорректный JSON" % (method, path))

    # ---------------------------------------------------------------- api

    def managed_channels(self):
        return self._request("GET", "/v1/user/managed_channel/",
                             params={"state_by_default_slot": "true"})

    def channel_id(self, group_id):
        if group_id in KNOWN_CHANNELS:
            return KNOWN_CHANNELS[group_id]
        data = self.managed_channels()
        items = data if isinstance(data, list) else data.get("results") or []
        for item in items:
            vk_group = (item.get("vk_group_id") or item.get("group_id")
                        or (item.get("vk") or {}).get("group_id"))
            if int(vk_group) == int(group_id):
                cid = item.get("id") or item.get("channel_id")
                KNOWN_CHANNELS[group_id] = cid
                return cid
        raise VKError("VK: канал для группы %s не найден" % group_id)

    def create_stream(self, group_id, title, when_local, preview=True,
                      wallpost=False, notify=False, chat=True, record=True,
                      category_id=None, permissions="public", settings=None,
                      description=""):
        """when_local — datetime в локальной таймзоне. category_id — uuid
        из categories(); применяется отдельным PUT (проверено 20.11).
        permissions — «public» (публичная, доступна всем; единственное
        принимаемое API значение для открытого доступа, проверено 21.11)
        или «by_link» (только по ссылке; для тестовых карточек).
        settings — экспортированные записываемые поля (native_fields);
        обязательные поля ниже выставляются после них и их переопределить
        не могут. Каждая карточка получает одноразовый ключ
        (is_temporary=true), необходимый для нативного старта по planned_at."""
        channel = self.channel_id(group_id)
        payload = {
            "vk_additional_url": "",
            "vk_group_id": str(group_id),
            "title_data": _title_data(title),
            "name": "",
        }
        if settings:
            payload.update(settings)
        payload.update({
            "vk_permissions": permissions,
            "is_vk_wallpost_create": "false" if not wallpost else "true",
            "is_playback_disabled": "false",
            "is_should_record": "true" if record else "false",
            "use_stream_preview_mode": "true" if preview else "false",
            "is_chat_disabled": "false" if chat else "true",
            "is_vk_notify_followers": "false" if not notify else "true",
            "is_temporary": "true",
            "planned_at": str(int(when_local.timestamp())),
            "vk_description": description,
        })
        created = self._request("POST", "/v1/channel/manage/vk/stream/", data=payload)
        data = created.get("data", created)
        slot = "sl_%s" % data["streamSlot"]["id"]
        if category_id:
            self.update_stream(channel, slot, category_id=category_id)
        return created, channel

    def update_stream(self, channel, slot, title=None, when_local=None,
                      category_id=None, preview=None, cover_image_id=None):
        """Редактирование параметров существующей трансляции (PUT)."""
        payload = {}
        if title is not None:
            payload["title_data"] = _title_data(title)
        if when_local is not None:
            payload["planned_at"] = str(int(when_local.timestamp()))
        if category_id is not None:
            payload["category_id"] = category_id
        if preview is not None:
            payload["use_stream_preview_mode"] = "true" if preview else "false"
        if cover_image_id is not None:
            payload["cover_image_id"] = str(cover_image_id)
        if not payload:
            return {}
        return self._request(
            "PUT", "/v1/channel/%s/manage/vk/stream/%s" % (channel, slot),
            data=payload)

    def go_live(self, channel, slot):
        """Перевод трансляции из предпросмотра в эфир (проверено 21.11:
        снятие preview-режима во время активного потока -> LIVE)."""
        self.update_stream(channel, slot, preview=False)
        stream = self.get_stream(channel, slot)
        state = (stream.get("data", stream).get("streamSlot") or {})
        if not state.get("isOnline") or state.get("isInPreviewMode"):
            raise VKError("VK: переход в эфир не подтверждён (online=%s preview=%s)"
                          % (state.get("isOnline"), state.get("isInPreviewMode")))
        return stream

    def categories(self, kind="irl"):
        data = self._request("GET", "/v1/public_video_stream/category/",
                             params={"type": kind})
        body = data.get("data", data)
        return body if isinstance(body, list) else (body.get("categories") or [])

    def category_id_by_name(self, name):
        for cat in self.categories():
            if (cat.get("title") or "").strip().lower() == name.strip().lower():
                return cat.get("id")
        raise VKError("VK: категория не найдена: " + name)

    def get_stream(self, channel, slot):
        return self._request(
            "GET", "/v1/channel/%s/manage/vk/stream/%s" % (channel, slot))

    def delete_stream(self, channel, slot):
        return self._request(
            "DELETE", "/v1/channel/%s/manage/vk/stream/%s" % (channel, slot))

    # ------------------------------------------------------------ helpers

    def upcoming_videos(self, group_id, title):
        """Запланированные live-карточки сообщества через официальный video.get
        (полный пользовательский токен vk-api-token.json)."""
        import requests as _rq
        token_path = os.path.join(
            os.path.dirname(SESSION_PATH), "vk-api-token.json")
        if not os.path.exists(token_path):
            return []
        with open(token_path, "r", encoding="utf-8") as fh:
            token = json.load(fh)["token"]
        response = _rq.get(
            "https://api.vk.com/method/video.get",
            params={
                "access_token": token, "v": "5.199",
                "owner_id": -abs(group_id), "count": 50, "sort": 2,
            },
            timeout=30,
        )
        body = response.json()
        items = (body.get("response") or {}).get("items") or []
        now = time.time()
        return [
            it for it in items
            if it.get("type") == "live" and (it.get("date") or 0) >= now - 8 * 86400
            and it.get("title") == title
        ]

    def _official_token(self):
        token_path = os.path.join(os.path.dirname(SESSION_PATH), "vk-api-token.json")
        with open(token_path, encoding="utf-8") as handle:
            return json.load(handle)["token"]

    def set_thumbnail(self, group_id, video_id, image_path):
        """Загрузить обложку через официальные video.* и вернуть photo_id."""
        token = self._official_token()
        response = self._http.get(
            "https://api.vk.com/method/video.getThumbUploadUrl",
            params={"access_token": token, "v": "5.199",
                    "owner_id": -abs(group_id)}, timeout=30)
        body = response.json()
        if "error" in body:
            raise VKError("VK getThumbUploadUrl: " + str(body["error"].get("error_msg"))[:160])
        upload_url = (body.get("response") or {}).get("upload_url")
        if not upload_url:
            raise VKError("VK: не получен upload URL обложки")
        with open(image_path, "rb") as image:
            uploaded_response = self._http.post(
                upload_url,
                files={"file": (os.path.basename(image_path), image, "image/jpeg")},
                timeout=120)
        uploaded = uploaded_response.json()
        if "error" in uploaded:
            raise VKError("VK: загрузка обложки отклонена")
        save_response = self._http.post(
            "https://api.vk.com/method/video.saveUploadedThumb",
            params={"access_token": token, "v": "5.199"},
            data={"owner_id": -abs(group_id), "video_id": int(video_id),
                  "thumb_json": json.dumps(uploaded, ensure_ascii=False),
                  "set_thumb": 1},
            timeout=30)
        saved = save_response.json()
        if "error" in saved:
            raise VKError("VK saveUploadedThumb: " + str(saved["error"].get("error_msg"))[:160])
        # 28.11 VK изменил конвракт: photo_id больше не возвращается на upload
        # (ответ upload — photoserver-стиль server/hash/…), photo_id теперь в
        # ответе saveUploadedThumb (response.photo_id)
        photo_id = (saved.get("response") or {}).get("photo_id") or uploaded.get("photo_id")
        if not photo_id:
            raise VKError("VK: saveUploadedThumb не вернул photo_id")
        return photo_id

    def video_get(self, group_id, source_id):
        """Одно видео сообщества через официальный video.get
        (полный пользовательский токен vk-api-token.json)."""
        import requests as _rq
        token = self._official_token()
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

    def video_token(self):
        """Web-токен приложения 52461373 (для методов api.vk.ru/api.vkvideo.ru).
        Живёт ~3 часа; обновляется через capture-tokens (нужен Chrome)."""
        token = getattr(self, "_video_token_cache", None)
        if token:
            return token
        with open(self._session_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        expires = data.get("video_token_expires") or 0
        if not data.get("video_token") or expires < time.time() + 120:
            raise VKSessionExpired(
                "VK: видео-токен истёк — выполните: python vk_live.py capture-tokens"
            )
        self._video_token_cache = data["video_token"]
        return data["video_token"]

    @staticmethod
    def _video_api(method, params):
        import requests as _rq
        response = _rq.post(
            "https://api.vk.ru/method/" + method,
            params={"v": "5.289", "client_id": "52461373"},
            data=params, timeout=30,
        )
        body = response.json()
        if "error" in body:
            err = body["error"]
            raise VKError("VK %s: %s %s" % (
                method, err.get("error_code"), str(err.get("error_msg"))[:120]))
        return body.get("response")

    def live_info(self, vk_owner_id, video_id):
        """slot и channel видео через официальный video.get
        (бессрочный пользовательский токен vk-api-token.json).
        Раньше использовался video.getByIds с 3-часовым video_token —
        он больше не нужен в штатном потоке."""
        item = self.video_get(abs(vk_owner_id), video_id)
        slot = item.get("vk_live_slot_url")
        channel = item.get("vk_live_channel_name")
        if not slot or not channel:
            raise VKError("VK: у видео %d_%d нет live-слота (эфир завершён?)"
                          % (vk_owner_id, video_id))
        return slot, channel

    def stream_credentials(self, stream):
        data = stream.get("data", stream)
        creds = data.get("credentials") or {}
        server = creds.get("streamServer") or DEFAULT_SERVER
        key = creds.get("streamKey")
        if not key:
            raise VKError("VK: у карточки нет ключа потока")
        return server, key


WRITABLE_VK_FIELDS = frozenset({
    "category_id", "description_data", "vk_description", "is_chat_disabled", "is_playback_disabled",
    "is_should_record", "is_vk_wallpost_create", "is_vk_notify_followers",
    "use_stream_preview_mode", "vk_additional_url",
})

PERMANENT_KEY_PATH = os.path.join(
    os.environ.get("LOCALAPPDATA", ""), "StreamPlanner", "vk-permanent-key.json")


def load_permanent_key():
    """Постоянный ключ потока канала VK (rtmp-сервер и ключ). Один на канал,
    не меняется между эфирами: каждый запуск потока по нему автоматически
    создаёт трансляцию. Захват: python vk_live.py capture-permanent-key."""
    if not os.path.exists(PERMANENT_KEY_PATH):
        raise VKError(
            "постоянный ключ VK не захвачен — выполните: "
            "python vk_live.py capture-permanent-key")
    with open(PERMANENT_KEY_PATH, encoding="utf-8") as fh:
        return json.load(fh)


def capture_permanent_key(group_id=226905947):
    """Прочитать постоянный ключ канала из формы создания трансляции
    VK Видео (al_video.php?act=a_add_new_live_trans_form) через браузер
    пользователя. Ничего не создаёт — форма только читается."""
    import wb

    wb.ensure_daemon()
    tabs = wb.call("list_tabs").get("tabs", [])
    vk_tabs = [t for t in tabs if "vkvideo.ru" in t.get("url", "")]
    if vk_tabs:
        wb.call("attach_tab", {"tabId": vk_tabs[0]["tabId"]})
        time.sleep(1)
    else:
        wb.ensure_chrome()
        wb.navigate("https://vkvideo.ru/", new_tab=True)
        time.sleep(8)
    raw = wb.evaluate(r'''(async () => {
      const ownerId = '-GROUP_ID';
      const r = await fetch('/al_video.php?act=a_add_new_live_trans_form&vk_platform=vkvideo', {
        method: 'POST',
        headers: {'Content-Type': 'application/x-www-form-urlencoded'},
        body: 'al=1&owner_id=' + ownerId
      });
      const t = await r.text();
      const cut = (needle) => {
        const i = t.indexOf(needle);
        return i < 0 ? '' : t.slice(Math.max(0, i - 400), i + 40);
      };
      return JSON.stringify({url_ctx: cut('video_live_trans_settings_url'),
                             key_ctx: cut('video_live_trans_settings_key')});
    })()'''.replace("GROUP_ID", str(group_id)))
    if not raw:
        raise VKError("не удалось прочитать форму VK — откройте vkvideo.ru под аккаунтом канала")
    ctx = json.loads(raw)

    def _value(context):
        # в ответе al_video.php HTML лежит внутри JSON-строки: атрибуты
        # экранированы как value=\"...\"; значение идёт ПЕРЕД id инпута
        marker = 'value=\\"'
        pos = context.rfind(marker)
        if pos < 0:
            return None
        start = pos + len(marker)
        end = context.find('\\"', start)
        if end <= start:
            return None
        # VK экранирует слэши в JSON-строках (rtmp:\/\/ -> rtmp://)
        return context[start:end].replace('\\/', '/')

    server = _value(ctx.get("url_ctx") or "")
    key = _value(ctx.get("key_ctx") or "")
    if not server or not key:
        raise VKError("постоянный ключ не найден в форме VK")
    payload = {"server": server, "key": key,
               "group_id": group_id, "captured_at": time.time()}
    os.makedirs(os.path.dirname(PERMANENT_KEY_PATH), exist_ok=True)
    with open(PERMANENT_KEY_PATH, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=1)
    print("постоянный ключ VK сохранён: %s" % PERMANENT_KEY_PATH)


def permanent_live_broadcast(group_id):
    """Активная трансляция, автоматически созданная постоянным ключом.
    Официальный video.get (бессрочный токен vk-api-token.json).
    Возвращает video_id или None."""
    token_path = os.path.join(os.path.dirname(SESSION_PATH), "vk-api-token.json")
    with open(token_path, encoding="utf-8") as fh:
        token = json.load(fh)["token"]
    response = requests.get("https://api.vk.com/method/video.get", params={
        "access_token": token, "v": "5.199", "owner_id": -abs(group_id),
        "count": 50, "sort": 2,
    }, timeout=30)
    body = response.json()
    if "error" in body:
        raise VKError("VK video.get: " + str(body["error"].get("error_msg"))[:160])
    for item in (body.get("response") or {}).get("items") or []:
        if item.get("type") == "live" and item.get("live_status") == "started":
            return item
    return None


def edit_broadcast(group_id, video_id, title=None, description=None):
    """Правка названия/описания трансляции официальным video.edit
    (работает и на идущем эфире)."""
    token_path = os.path.join(os.path.dirname(SESSION_PATH), "vk-api-token.json")
    with open(token_path, encoding="utf-8") as fh:
        token = json.load(fh)["token"]
    params = {"access_token": token, "v": "5.199",
              "owner_id": -abs(group_id), "video_id": int(video_id)}
    if title is not None:
        params["name"] = title
    if description is not None:
        params["desc"] = description
    response = requests.post("https://api.vk.com/method/video.edit",
                             data=params, timeout=30)
    body = response.json()
    if "error" in body:
        raise VKError("VK video.edit: " + str(body["error"].get("error_msg"))[:160])
    return True


def _vk_admin_url(video_id):
    return ("https://cabinet.vkvideo.ru/dashboard/"
            "?section=video_video_analytics&vid=%s" % video_id)


VK_LIVES_URLS = {226905947: "https://vkvideo.ru/@mro_tskhwe/lives"}


class VKPlatform:
    name = "vk"

    def __init__(self, client=None):
        self.client = client or VKLive()
        self._group_id = 226905947

    # ------------------------------------------------------------- covers

    def _ensure_cover(self, group_id, video_id, channel, slot, cover):
        """Гарантия обложки VK: видео-обложка (официальный API, 3 попытки,
        иначе явная ошибка) + привязка к live-слоту (с 28.11 платформа
        отклоняет cover_image_id — регрессия VK; сбой привязки = предупреждение,
        видео-обложка уже установлена). Вызывается и для новых, и для
        найденных существующих карточек — обложка не теряется молча."""
        if not cover:
            return
        if not os.path.isabs(cover):
            cover = os.path.join(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__))), cover)
        if not os.path.exists(cover):
            raise RuntimeError("VK: файл обложки не найден: %s" % cover)
        item = self.client.video_get(group_id, video_id)
        if not item.get("image"):
            last_exc = None
            for attempt in range(3):
                try:
                    self.client.set_thumbnail(group_id, video_id, cover)
                    last_exc = None
                    break
                except VKError as exc:
                    last_exc = exc
                    time.sleep(3)
            if last_exc is not None:
                raise RuntimeError(
                    "VK: обложка не загружена после 3 попыток — %s" % last_exc)
            item = self.client.video_get(group_id, video_id)
            if not item.get("image"):
                raise RuntimeError("VK: обложка загружена, но не подтверждена")
        stream = self.client.get_stream(channel, slot)
        if not ((stream.get("data", stream).get("streamSlot") or {})
                .get("coverImageUrl")):
            try:
                photo_id = self.client.set_thumbnail(group_id, video_id, cover)
                self.client.update_stream(channel, slot, cover_image_id=photo_id)
            except VKError as exc:
                print("VK: предупреждение — обложка не привязана к live-слоту "
                      "(%s); видео-обложка установлена" % str(exc)[:120])

    def ensure_broadcast(self, template, when, *, test):
        common = template["common"]
        settings = template["vk"]
        group_id = int(settings["group_id"])
        self._group_id = group_id
        if settings.get("mode") == "permanent" and not test:
            # Постоянный ключ: карточку не создаём — VK сам создаст трансляцию
            # при подаче потока, а runner применит название/описание/обложку
            # через официальный API. Ключ в OBS постоянный, менять не нужно.
            load_permanent_key()  # ошибка с инструкцией, если не захвачен
            return BroadcastInfo(self.name, "permanent",
                                 VK_LIVES_URLS.get(group_id,
                                     "https://vkvideo.ru/club%d/lives" % group_id),
                                 False)
        cover = common.get("cover", "")
        for item in self.client.upcoming_videos(group_id, common["title"]):
            slot, channel = self.client.live_info(-abs(group_id), item["id"])
            try:
                stream = self.client.get_stream(channel, slot)
            except VKError:
                continue  # завершённая карточка уже удалена из внутреннего API
            state = stream.get("data", stream).get("streamSlot") or {}
            if state.get("plannedAt") and abs(state["plannedAt"] - when.timestamp()) > 600:
                continue
            if state.get("isOnline"):
                raise RuntimeError("VK: карточка на это время уже идёт")
            self._ensure_cover(group_id, item["id"], channel, slot, cover)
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
            description=common.get("description", ""),
        )
        data = created.get("data", created)
        slot = "sl_%s" % data["streamSlot"]["id"]
        video_id = data["video"]["vkVideoId"]
        self._ensure_cover(group_id, video_id, channel, slot, cover)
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

    def credentials(self, broadcast_id):
        """rtmp-сервер и ключ карточки (только для диагностики)."""
        channel, slot = broadcast_id.split("/", 1)
        stream = self.client.get_stream(channel, slot)
        return self.client.stream_credentials(stream)

    def delete_broadcast(self, broadcast_id):
        channel, slot = broadcast_id.split("/", 1)
        self.client.delete_stream(channel, slot)

    def export_settings(self, source_id):
        self._group_id = 226905947
        item = self.client.video_get(self._group_id, source_id)
        native = {}
        try:
            slot, channel = self.client.live_info(-self._group_id, int(source_id))
            stream = self.client.get_stream(channel, slot)
            state = (stream.get("data", stream).get("streamSlot") or {})
            native = {key: value for key, value in state.items() if key in WRITABLE_VK_FIELDS}
        except VKError:
            # завершённая карточка уже удалена из внутреннего API —
            # обязательные флаги задаются дефолтами шаблона
            native = {}
        return {
            "common": {"title": item.get("title", ""),
                       "description": item.get("description", ""),
                       "cover_url": max(item.get("image", []), key=lambda x: x.get("width", 0), default={}).get("url", ""),
                       "access": "public"},
            "platform": {"group_id": self._group_id, "preview": True,
                         "wallpost": True, "notify": True, "record": True,
                         "native_fields": native},
        }


def ensure_vk_stream(group_id, title, when_local, permissions="public"):
    """Идемпотентно: найти запланированную трансляцию сообщества с таким
    названием и плановым временем (±10 мин, поле streamSlot.plannedAt)
    или создать новую. Возвращает (info, created): info = {url, server, key}."""
    client = VKLive()
    for item in client.upcoming_videos(group_id, title):
        slot, channel = client.live_info(-abs(group_id), item["id"])
        stream = client.get_stream(channel, slot)
        data = stream.get("data", stream)
        planned = (data.get("streamSlot") or {}).get("plannedAt")
        if planned and abs(planned - when_local.timestamp()) > 600:
            continue
        server, key = client.stream_credentials(stream)
        return {"url": "https://vkvideo.ru/live%d_%d" % (-abs(group_id), item["id"]),
                "server": server, "key": key}, False
    created, channel = client.create_stream(group_id, title, when_local,
                                            permissions=permissions)
    data = created.get("data", created)
    slot = "sl_%s" % data["streamSlot"]["id"]
    stream = client.get_stream(channel, slot)
    server, key = client.stream_credentials(stream)
    video = data.get("video") or {}
    video_id = video.get("vkVideoId")
    return {"url": "https://vkvideo.ru/live%d_%d" % (-abs(group_id), video_id),
            "server": server, "key": key}, True


# ---------------------------------------------------------------- capture

def capture_tokens():
    """Получить свежий web-токен приложения vkvideo.ru (app 53729707) из
    активной браузерной сессии через WebBridge (endpoint сайта al_video.php).
    Перед вызовом нужна вкладка vkvideo.ru — подключаемся к существующей
    или открываем новую."""
    import wb

    wb.ensure_daemon()
    tabs = wb.call("list_tabs").get("tabs", [])
    vk_tabs = [t for t in tabs if "vkvideo.ru" in t.get("url", "")]
    if vk_tabs:
        wb.call("attach_tab", {"tabId": vk_tabs[0]["tabId"]})
        time.sleep(1)
    else:
        wb.ensure_chrome()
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
      return JSON.stringify({token: el.access_token, expires: el.expires || null});
    })()''')
    if not raw:
        raise VKError(
            "не удалось получить токен vkvideo.ru — откройте vkvideo.ru под аккаунтом канала"
        )
    data = json.loads(raw)
    # второй токен — для методов api.vk.ru (video.getByIds и т.п.)
    raw2 = wb.evaluate(r'''(async () => {
      const r = await fetch('/al_video.php?act=web_token', {
        method: 'POST',
        headers: {'Content-Type': 'application/x-www-form-urlencoded'},
        body: 'version=1&app_id=52461373'
      });
      const j = await r.json();
      const el = Array.isArray(j) ? j[0] : j;
      return JSON.stringify({token: el.access_token, expires: el.expires || null});
    })()''')
    data2 = json.loads(raw2) if raw2 else {}
    payload = {"web_token": data["token"], "web_token_expires": data.get("expires"),
               "video_token": data2.get("token"),
               "video_token_expires": data2.get("expires"),
               "device_id": str(uuid.uuid4()),
               "app_id": DEFAULT_APP_ID, "captured_at": time.time()}
    os.makedirs(os.path.dirname(SESSION_PATH), exist_ok=True)
    with open(SESSION_PATH, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=1)
    print("сессия VK сохранена: %s (токен до %s)" % (
        SESSION_PATH, time.strftime("%H:%M:%S", time.localtime(data["expires"] or 0))))


# ---------------------------------------------------------------- CLI

def main():
    parser = argparse.ArgumentParser(description="VK Video live API")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("capture-tokens", help="захватить токен из Chrome (WebBridge)")
    sub.add_parser("capture-permanent-key", help="прочитать постоянный ключ канала из студии VK (WebBridge, только чтение)")
    sub.add_parser("channels", help="список управляемых каналов")

    p = sub.add_parser("create", help="создать запланированную трансляцию")
    p.add_argument("--group", type=int, default=226905947)
    p.add_argument("--title", required=True)
    p.add_argument("--when", required=True, help="YYYY-MM-DD HH:MM (локальное)")

    p = sub.add_parser("get", help="данные трансляции (ключ не печатается)")
    p.add_argument("channel")
    p.add_argument("slot")
    p.add_argument("--show-key", action="store_true")

    p = sub.add_parser("delete", help="удалить трансляцию")
    p.add_argument("channel")
    p.add_argument("slot")

    args = parser.parse_args()

    if args.cmd == "capture-tokens":
        capture_tokens()
        return 0
    if args.cmd == "capture-permanent-key":
        capture_permanent_key()
        return 0

    client = VKLive()
    if args.cmd == "channels":
        print(json.dumps(client.managed_channels(), ensure_ascii=False)[:2000])
    elif args.cmd == "create":
        import datetime
        when = datetime.datetime.strptime(args.when, "%Y-%m-%d %H:%M")
        created, channel = client.create_stream(args.group, args.title, when)
        print(json.dumps({"channel": channel, "created": created}, ensure_ascii=False)[:800])
    elif args.cmd == "get":
        stream = client.get_stream(args.channel, args.slot)
        if not args.show_key:
            for k in ("stream_key", "key", "rtmp_key", "private_hash"):
                if isinstance(stream, dict) and k in stream:
                    stream[k] = "***"
        print(json.dumps(stream, ensure_ascii=False)[:1500])
    elif args.cmd == "delete":
        client.delete_stream(args.channel, args.slot)
        print("удалено:", args.slot)
    return 0


if __name__ == "__main__":
    sys.exit(main())
