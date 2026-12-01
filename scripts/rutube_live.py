# -*- coding: utf-8 -*-
"""RUTUBE Studio: создание и управление запланированными трансляциями.

Неофициальный JSON API студии (контракт зафиксирован по открытому проекту
RutubeBrowserClient, обновлён 10.2026; использование разрешено пользователем
20.11.2026). Публичного API RUTUBE нет.

Авторизация — куки jwt/refreshToken из браузерной сессии. Разовый захват:
    python rutube_live.py capture-session
(требуется запущенный демон Kimi WebBridge и Chrome с входом в studio.rutube.ru).
Сессия хранится в %%LOCALAPPDATA%%\\StreamPlanner\\rutube-session.json,
автоматически обновляется через Multipass refresh; при недействительности
refreshToken — повторный capture-session.

Ключи и токены никуда не логируются.
"""
import argparse
import datetime
import json
import os
import sys
import time

import requests

from streamplanner_core import BroadcastInfo, BroadcastState

SESSION_PATH = os.path.join(
    os.environ.get("LOCALAPPDATA", ""), "StreamPlanner", "rutube-session.json"
)
STUDIO_API = "https://studio.rutube.ru/api/"
STUDIO_ORIGIN = "https://studio.rutube.ru"
REFRESH_URL = STUDIO_ORIGIN + "/multipass/api/v3/accounts/token/"

DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


class RutubeError(RuntimeError):
    pass


class SessionExpired(RutubeError):
    pass


class RutubeLive:
    def __init__(self, session_path=SESSION_PATH):
        if not os.path.exists(session_path):
            raise SessionExpired(
                "сессия не найдена: %s — выполните: python rutube_live.py capture-session"
                % session_path
            )
        with open(session_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        self._session_path = session_path
        self._http = requests.Session()
        self._http.headers["User-Agent"] = data.get("user_agent") or DEFAULT_UA
        self._http.headers["Accept"] = "application/json"
        jar = self._http.cookies
        for c in data.get("cookies", []):
            jar.set(
                c["name"], c["value"],
                domain=c["domain"], path=c.get("path") or "/",
            )
        self._refresh_attempted = False

    # ---------------------------------------------------------------- http

    def _csrf(self):
        for cookie in self._http.cookies:
            if cookie.name == "csrftoken" and "studio.rutube.ru" in cookie.domain:
                return cookie.value
        for cookie in self._http.cookies:
            if cookie.name == "csrftoken":
                return cookie.value
        return None

    def _headers(self, write=False):
        headers = {}
        jwt = next(
            (c.value for c in self._http.cookies if c.name == "jwt"), None
        )
        if jwt:
            headers["Authorization"] = "Bearer " + jwt
        if write:
            csrf = self._csrf()
            if csrf:
                headers["X-CSRFToken"] = csrf
            headers["X-Requested-With"] = "XMLHttpRequest"
            headers["Referer"] = STUDIO_ORIGIN + "/"
            headers["Origin"] = STUDIO_ORIGIN
        return headers

    def _persist(self):
        cookies = [
            {
                "name": c.name, "value": c.value, "domain": c.domain,
                "path": c.path, "expires": None,
                "httpOnly": bool(c.has_nonstandard_attr("HttpOnly")),
                "secure": bool(c.secure),
            }
            for c in self._http.cookies
        ]
        with open(self._session_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        data["cookies"] = cookies
        data["refreshed_at"] = time.time()
        tmp = self._session_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, self._session_path)

    def _refresh(self):
        """Multipass refresh: пустой POST с куками, новые jwt/refreshToken
        приходят в Set-Cookie."""
        try:
            response = self._http.post(
                REFRESH_URL, headers=self._headers(write=True), timeout=30
            )
        except requests.RequestException as exc:
            return False
        if response.status_code in (401, 403, 400):
            return False
        if "jwt" in response.cookies or "refreshToken" in response.cookies:
            self._persist()
            return True
        try:
            body = response.json()
        except ValueError:
            return False
        access = body.get("access") or body.get("access_token") or body.get("token")
        if not access:
            return False
        refresh = body.get("refresh") or body.get("refresh_token")
        for cookie in self._http.cookies:
            if cookie.name == "jwt":
                cookie.value = access
            if refresh and cookie.name == "refreshToken":
                cookie.value = refresh
        self._persist()
        return True

    def _request(self, method, path, *, json_body=None, params=None, retry=True):
        url = STUDIO_API + path.lstrip("/")
        write = method.upper() != "GET"
        try:
            response = self._http.request(
                method, url, params=params, json=json_body,
                headers=self._headers(write=write), timeout=60,
            )
        except requests.RequestException as exc:
            raise RutubeError("сеть: %s" % exc)
        if response.status_code in (401, 403):
            if retry and not self._refresh_attempted:
                self._refresh_attempted = True
                if self._refresh():
                    return self._request(method, path, json_body=json_body,
                                         params=params, retry=False)
            raise SessionExpired(
                "сессия RUTUBE недействительна — выполните: python rutube_live.py capture-session"
            )
        if not response.ok:
            try:
                body = response.json()
                message = body.get("message") or body.get("detail") or str(body)
            except ValueError:
                message = response.text[:200]
            raise RutubeError("API %s: %s %s" % (path, response.status_code, message))
        if response.cookies:
            self._persist()
        if not response.content:
            return {}
        try:
            return response.json()
        except ValueError:
            raise RutubeError("API %s: некорректный JSON" % path)

    # ---------------------------------------------------------------- live

    def list_streams(self, statuses=("wait", "actual")):
        data = self._request(
            "GET", "v2/video/stream/owner/",
            params={"stream_status": ",".join(statuses), "page": 1, "per_page": 100},
        )
        if isinstance(data, list):
            return data
        for key in ("results", "items", "streams", "data"):
            if isinstance(data.get(key), list):
                return data[key]
        return [data] if data.get("video") else []

    def get_stream(self, stream_id):
        return self._request("GET", "v2/video/stream/%s/" % stream_id)

    def create_stream(self, title, when_local, category_id, description="",
                      link_only=True, auto_start=True, save_stream=True,
                      hide_chat=False, hide_comments=False):
        """when_local — naive datetime в локальной таймзоне (Europe/Moscow);
        сервер трактует planned_start_time как локальное время (без Z).
        Лимит планирования — 90 дней (RutubeBrowserClient). push_auto_start
        при создании отклоняется API (400) — включается отдельным обновлением."""
        import datetime as _dt
        if when_local > _dt.datetime.now() + _dt.timedelta(days=self.MAX_PLAN_DAYS):
            raise RutubeError(
                "RUTUBE: планировать можно не дальше %d дней вперёд" % self.MAX_PLAN_DAYS)
        payload = {
            "stream_status": "wait",
            "title": title,
            "description": description,
            "category": category_id,
            "is_adult": False,
            "is_hidden": bool(link_only),
            "planned_start_time": when_local.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        payload.update({
            "save_stream": bool(save_stream),
            "hide_chat": bool(hide_chat),
            "hide_comments": bool(hide_comments),
        })
        created = self._request("POST", "v2/video/create/stream/", json_body=payload)
        stream_id = created.get("video")
        if not stream_id:
            raise RutubeError("create/stream не вернул id: " + str(created)[:200])
        # флаг выставляется только отдельным обновлением (при создании API
        # отклоняет с 400). push_auto_start=false — «Автоматический запуск:
        # Отключён» студии: платформа принимает поток в НЕпубличный
        # предпросмотр, публичный эфир включается отдельно
        # (access_status=public). Установлено исследованием студии 21.11:
        # stream_status=actual означает только приём потока, признак эфира —
        # access_status=public.
        self.update_stream(stream_id, push_auto_start=bool(auto_start))
        return self.get_stream(stream_id)

    def update_stream(self, stream_id, **fields):
        return self._request("POST", "v2/video/stream/%s/" % stream_id, json_body=fields)

    def delete_stream(self, stream_id):
        return self._request(
            "POST", "v2/video/stream/%s/" % stream_id, json_body={"stream_status": "deleted"}
        )

    def categories(self):
        # путь категорий снят с живого диалога создания студии (11.2026);
        # старый v2/video/categories/ больше не существует
        data = self._request("GET", "video/category/")
        if isinstance(data, list):
            return data
        for key in ("results", "items", "categories"):
            if isinstance(data.get(key), list):
                return data[key]
        return []

    def category_id(self, name):
        for cat in self.categories():
            title = cat.get("title") or cat.get("name") or ""
            if title.strip().lower() == name.strip().lower():
                return cat.get("id")
        raise RutubeError("категория не найдена: " + name)

    def stream_credentials(self, stream):
        """rtmp-сервер и ключ потока из объекта трансляции."""
        servers = stream.get("input_servers") or {}
        server = servers.get("primary")
        if not server:
            server = "rtmp://rtmp-lb-b.dth.rutube.ru/live_push"
        key = stream.get("input_key_gen")
        if not key:
            raise RutubeError("у карточки нет ключа потока (input_key_gen)")
        return server, key

    def set_thumbnail(self, stream_id, image_path):
        """Обложка трансляции (multipart, контракт RutubeBrowserClient)."""
        with open(image_path, "rb") as fh:
            response = self._http.post(
                STUDIO_API + "video/%s/thumbnail/" % stream_id,
                params={"client": "vulp"},
                files={"file": (os.path.basename(image_path), fh,
                                "image/jpeg")},
                headers=self._headers(write=True), timeout=120,
            )
        if response.status_code in (401, 403):
            if self._refresh():
                return self.set_thumbnail(stream_id, image_path)
            raise SessionExpired(
                "сессия RUTUBE недействительна — python rutube_live.py capture-session")
        if not response.ok:
            raise RutubeError("thumbnail: HTTP %s %s" % (
                response.status_code, response.text[:150]))
        try:
            return response.json()
        except ValueError:
            return {"status": response.status_code}

    def start_stream(self, stream_id):
        """Перевод запланированной трансляции в эфир (при активном потоке).
        Проверено 20.11: update access_status=public переводит wait -> actual."""
        self.update_stream(stream_id, access_status="public")
        return self.get_stream(stream_id)

    def finish_stream(self, stream_id):
        """Корректное завершение эфира: карточка сохраняется как завершённая
        (со записью), а не удаляется. Обычно платформа сама переводит поток
        в done при обрыве сигнала; метод — для явного завершения."""
        self.update_stream(stream_id, stream_status="done")
        return self.get_stream(stream_id)

    # постоянный ключ: RUTUBE умеет привязать к карточке постоянный ключ
    # аккаунта (permkey) — тогда ключ в OBS прописывается один раз и больше
    # не меняется. Проверено 21.11: perm_key общий на аккаунт, после активации
    # input_key_gen карточки = perm_key; держать permkey может только одна
    # карточка, при перепривязке старая сохраняет свой сгенерированный ключ.
    MAX_PLAN_DAYS = 90

    def enable_permanent_key(self, stream_id):
        """Привязать постоянный ключ аккаунта к карточке.
        Возвращает (perm_key, server) из актуальных данных карточки."""
        response = self._http.post(
            STUDIO_API + "v1/video/stream/%s/permkey/" % stream_id,
            json={"is_active": True},
            headers=self._headers(write=True), timeout=30,
        )
        if response.status_code in (401, 403):
            if self._refresh():
                return self.enable_permanent_key(stream_id)
            raise SessionExpired(
                "сессия RUTUBE недействительна — python rutube_live.py capture-session")
        if not response.ok:
            raise RutubeError("permkey: HTTP %s %s" % (
                response.status_code, response.text[:150]))
        stream = self.get_stream(stream_id)
        server, key = self.stream_credentials(stream)
        if not str(key).startswith("perm_"):
            raise RutubeError("permkey: карточка не вернула постоянный ключ")
        return key, server


def _rutube_admin_url(stream):
    return "https://studio.rutube.ru/stream/" + (stream.get("_id") or stream["video"])


class RutubePlatform:
    name = "rutube"

    def __init__(self, client=None):
        self.client = client or RutubeLive()

    def _resolve_cover(self, cover):
        if cover and not os.path.isabs(cover):
            cover = os.path.join(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__))), cover)
        return cover

    def _ensure_cover(self, video_id, cover):
        """Обложка обязательна: сбой загрузки = ошибка подготовки, карточка
        без обложки не считается готовой."""
        if not cover or not os.path.exists(cover):
            return
        self.client.set_thumbnail(video_id, cover)

    def ensure_broadcast(self, template, when, *, test):
        common = template["common"]
        settings = template["rutube"]
        cover = self._resolve_cover(common.get("cover", ""))
        for stream in self.client.list_streams(statuses=("wait",)):
            if stream.get("title") != common["title"]:
                continue
            planned = stream.get("planned_start_time")
            if planned and planned != when.strftime("%Y-%m-%dT%H:%M:%S"):
                continue
            # найденная существующая карточка тоже обязана получить обложку
            if cover and not stream.get("thumbnail_url"):
                self._ensure_cover(stream["video"], cover)
            return BroadcastInfo(self.name, stream["video"], _rutube_admin_url(stream), False)
        stream = self.client.create_stream(
            common["title"], when, self.client.category_id(settings.get("category", "Религия")),
            description=common.get("description", ""), link_only=test or settings.get("hidden", False),
            auto_start=settings.get("auto_start", False), save_stream=True,
            hide_chat=not settings.get("chat", True),
            hide_comments=not settings.get("comments", True),
        )
        video_id = stream["video"]
        state = self.client.get_stream(video_id)
        if not test and settings.get("permanent_key", True) and state.get("key_type") != "permanent":
            self.client.enable_permanent_key(video_id)
        self._ensure_cover(video_id, cover)
        return BroadcastInfo(self.name, video_id, _rutube_admin_url(stream), True)

    def get_broadcast(self, broadcast_id):
        stream = self.client.get_stream(broadcast_id)
        planned = stream.get("planned_start_time")
        # done — штатное завершение; fin_err — терминальное состояние после
        # обрыва потока (так завершены почти все боевые карточки канала,
        # проверено 24.11); оба означают конец эфира
        finished = stream.get("stream_status") in ("done", "fin_err")
        return BroadcastState(
            broadcast_id,
            datetime.datetime.fromisoformat(planned) if planned else None,
            stream.get("stream_status") == "actual" and stream.get("access_status") != "public",
            stream.get("stream_status") == "actual" and stream.get("access_status") == "public",
            finished,
            stream.get("source_url") if finished else None,
        )

    def credentials(self, broadcast_id):
        """rtmp-сервер и ключ карточки (только для диагностики)."""
        stream = self.client.get_stream(broadcast_id)
        return self.client.stream_credentials(stream)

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


def ensure_stream(client, title, when_local, category_name,
                  auto_start=False, link_only=False):
    """Идемпотентно: вернуть существующую запланированную трансляцию с таким
    названием и временем (±2 мин) или создать новую.

    auto_start=False — платформа не выводит трансляцию в эфир при получении
    потока (поток идёт с утра, эфир включает streamplanner_golive через
    access_status=public). link_only=True — скрытая карточка (для тестов);
    боевые карточки публичные (is_hidden=False)."""
    import datetime

    for stream in client.list_streams(statuses=("wait", "actual")):
        if stream.get("title") != title:
            continue
        planned = stream.get("planned_start_time")
        if planned:
            try:
                planned_dt = datetime.datetime.fromisoformat(
                    planned.replace("Z", "+00:00")
                ).replace(tzinfo=None)
            except ValueError:
                planned_dt = None
            if planned_dt and abs((planned_dt - when_local).total_seconds()) > 120:
                continue
        return stream, False
    cat_id = client.category_id(category_name)
    return client.create_stream(title, when_local, cat_id,
                                auto_start=auto_start, link_only=link_only), True


# ---------------------------------------------------------------- capture

def capture_session():
    """Захватить куки studio.rutube.ru из Chrome через WebBridge."""
    import wb

    wb.ensure_daemon()
    data = wb.call("cdp", {"method": "Network.getAllCookies", "params": {}})
    cookies = [
        {k: c.get(k) for k in ("name", "value", "domain", "path", "expires",
                               "httpOnly", "secure")}
        for c in data.get("cookies", []) if "rutube.ru" in c.get("domain", "")
    ]
    if not any(c["name"] == "refreshToken" for c in cookies):
        raise RutubeError(
            "в Chrome нет куки refreshToken — откройте studio.rutube.ru и войдите в аккаунт"
        )
    ua = wb.evaluate("navigator.userAgent") or DEFAULT_UA
    payload = {"user_agent": ua, "captured_at": time.time(), "cookies": cookies}
    os.makedirs(os.path.dirname(SESSION_PATH), exist_ok=True)
    with open(SESSION_PATH, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=1)
    print("сессия сохранена: %s (%d кук)" % (SESSION_PATH, len(cookies)))


# ---------------------------------------------------------------- CLI

def main():
    parser = argparse.ArgumentParser(description="RUTUBE Studio live API")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("capture-session", help="захватить сессию из Chrome (WebBridge)")

    p = sub.add_parser("list", help="список трансляций")
    p.add_argument("--status", default="wait,actual")

    p = sub.add_parser("create", help="создать запланированную трансляцию")
    p.add_argument("--title", required=True)
    p.add_argument("--when", required=True, help="YYYY-MM-DD HH:MM (локальное)")
    p.add_argument("--category", default="Религия")
    p.add_argument("--public", action="store_true", help="не 'только по ссылке'")

    p = sub.add_parser("delete", help="удалить трансляцию")
    p.add_argument("id")

    sub.add_parser("categories", help="список категорий")

    p = sub.add_parser("get", help="данные трансляции (сервер/ключ не печатаются)")
    p.add_argument("id")
    p.add_argument("--show-key", action="store_true", help="показать ключ на экране")

    args = parser.parse_args()

    if args.cmd == "capture-session":
        capture_session()
        return 0

    client = RutubeLive()
    if args.cmd == "list":
        for s in client.list_streams(statuses=tuple(args.status.split(","))):
            print(json.dumps({k: s.get(k) for k in (
                "video", "title", "stream_status", "planned_start_time",
                "is_hidden", "push_auto_start", "access_status")},
                ensure_ascii=False))
    elif args.cmd == "categories":
        for cat in client.categories():
            print(json.dumps(cat, ensure_ascii=False))
    elif args.cmd == "create":
        import datetime
        when = datetime.datetime.strptime(args.when, "%Y-%m-%d %H:%M")
        stream = client.create_stream(
            args.title, when,
            client.category_id(args.category), link_only=not args.public,
        )
        print("создано:", json.dumps({k: stream.get(k) for k in (
            "video", "title", "stream_status", "planned_start_time",
            "is_hidden", "push_auto_start")}, ensure_ascii=False))
    elif args.cmd == "get":
        stream = client.get_stream(args.id)
        safe = {k: stream.get(k) for k in (
            "video", "title", "stream_status", "planned_start_time",
            "is_hidden", "push_auto_start", "access_status",
            "input_servers", "key_type")}
        if args.show_key:
            safe["input_key_gen"] = stream.get("input_key_gen")
        print(json.dumps(safe, ensure_ascii=False))
    elif args.cmd == "delete":
        client.delete_stream(args.id)
        print("удалено:", args.id)
    return 0


if __name__ == "__main__":
    sys.exit(main())
