# -*- coding: utf-8 -*-
"""RUTUBE Studio: создание и запуск трансляций через внутренний JSON API
(разрешение пользователя 20.11.2026). Сессия (куки jwt/refreshToken) хранится
только в %LOCALAPPDATA%\\StreamPlanner\\rutube-session.json и обновляется через
Multipass refresh или автоперезахват из браузера через WebBridge.
"""
import argparse
import datetime
import json
import os
import sys
import time

import http_api
from streamplanner_core import BroadcastInfo, format_title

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
    def __init__(self, session_path=SESSION_PATH, http=None, browser_recapture=False):
        self._session_path = session_path
        self._http = http or http_api
        self._browser_recapture = browser_recapture
        self._refresh_attempted = False
        self._recapture_attempted = False
        self._loaded = False

    def _ensure_loaded(self):
        if not self._loaded:
            self._load()
            self._loaded = True

    def _load(self):
        if not os.path.exists(self._session_path):
            raise SessionExpired("сессия RUTUBE не найдена — откройте studio.rutube.ru в браузере")
        with open(self._session_path, encoding="utf-8") as fh:
            data = json.load(fh)
        self._ua = data.get("user_agent") or DEFAULT_UA
        self._cookie_list = data.get("cookies", [])
        self._cookies = {}
        for c in self._cookie_list:
            if c["name"] == "csrftoken" and "studio.rutube.ru" in c.get("domain", ""):
                self._cookies["csrftoken"] = c["value"]
            else:
                self._cookies.setdefault(c["name"], c["value"])

    def _save(self):
        known = {(c["name"], c.get("domain", ".rutube.ru")) for c in self._cookie_list}
        for k, v in self._cookies.items():
            if (k, ".rutube.ru") not in known and not any(
                    c["name"] == k for c in self._cookie_list):
                self._cookie_list.append({"name": k, "value": v, "domain": ".rutube.ru", "path": "/"})
            else:
                for c in self._cookie_list:
                    if c["name"] == k:
                        c["value"] = v
        payload = {"user_agent": self._ua, "captured_at": time.time(), "cookies": self._cookie_list}
        tmp = self._session_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, self._session_path)

    def _cookie_header(self):
        return "; ".join("%s=%s" % (k, v) for k, v in self._cookies.items())

    def _headers(self, write=False):
        self._ensure_loaded()
        headers = {"User-Agent": self._ua, "Accept": "application/json",
                   "Cookie": self._cookie_header()}
        if self._cookies.get("jwt"):
            headers["Authorization"] = "Bearer " + self._cookies["jwt"]
        if write:
            if self._cookies.get("csrftoken"):
                headers["X-CSRFToken"] = self._cookies["csrftoken"]
            headers["X-Requested-With"] = "XMLHttpRequest"
            headers["Referer"] = STUDIO_ORIGIN + "/"
            headers["Origin"] = STUDIO_ORIGIN
        return headers

    def _refresh(self):
        self._ensure_loaded()
        resp = self._http.request(
            "POST", REFRESH_URL, headers=self._headers(write=True))
        if resp.status_code in (400, 401, 403):
            return False
        if "jwt" in resp.cookies or "refreshToken" in resp.cookies:
            self._cookies.update(resp.cookies)
            self._save()
            return True
        try:
            body = resp.json()
        except ValueError:
            return False
        access = body.get("access") or body.get("access_token") or body.get("token")
        if not access:
            return False
        self._cookies["jwt"] = access
        if body.get("refresh") or body.get("refresh_token"):
            self._cookies["refreshToken"] = body.get("refresh") or body.get("refresh_token")
        self._save()
        return True

    def _recapture(self):
        if not self._browser_recapture:
            return False
        if self._recapture_attempted:
            return False
        self._recapture_attempted = True
        try:
            capture_session(self._session_path)
        except Exception:
            return False
        self._refresh_attempted = False
        self._load()
        return True

    def _request(self, method, path, *, json_body=None, params=None, files=None, retry=True):
        self._ensure_loaded()
        resp = self._http.request(
            method, STUDIO_API + path.lstrip("/"), params=params, json_body=json_body,
            files=files, headers=self._headers(write=method.upper() != "GET"))
        if resp.status_code in (401, 403) and retry:
            if not self._refresh_attempted:
                self._refresh_attempted = True
                if self._refresh():
                    return self._request(method, path, json_body=json_body, params=params,
                                         files=files, retry=False)
            if self._recapture():
                self._refresh()
                return self._request(method, path, json_body=json_body, params=params,
                                     files=files, retry=False)
            raise SessionExpired("сессия RUTUBE недействительна — откройте studio.rutube.ru")
        if resp.status_code in (401, 403):
            raise SessionExpired("сессия RUTUBE недействительна — откройте studio.rutube.ru")
        if not resp.ok:
            raise RutubeError("RUTUBE %s: HTTP %d %s" % (path, resp.status_code, resp.text[:200]))
        return resp.json() if resp.body else {}

    def categories(self):
        data = self._request("GET", "video/category/")
        if isinstance(data, list):
            return data
        for key in ("results", "items", "categories"):
            if isinstance(data.get(key), list):
                return data[key]
        return []

    def category_id(self, name):
        for cat in self.categories():
            if (cat.get("title") or cat.get("name") or "").strip().lower() == name.strip().lower():
                return cat.get("id")
        raise RutubeError("категория не найдена: " + name)

    def create_stream(self, title, when_local, category_id, description=""):
        payload = {
            "stream_status": "wait",
            "title": title,
            "description": description,
            "category": category_id,
            "is_adult": False,
            "is_hidden": False,
            "planned_start_time": when_local.strftime("%Y-%m-%dT%H:%M:%S"),
            "save_stream": True,
            "hide_chat": False,
            "hide_comments": False,
        }
        created = self._request("POST", "v2/video/create/stream/", json_body=payload)
        stream_id = created.get("video")
        if not stream_id:
            raise RutubeError("create/stream не вернул id")
        self.update_stream(stream_id, push_auto_start=False)
        return stream_id

    def get_stream(self, stream_id):
        return self._request("GET", "v2/video/stream/%s/" % stream_id)

    def update_stream(self, stream_id, **fields):
        return self._request("POST", "v2/video/stream/%s/" % stream_id, json_body=fields)

    def go_live(self, stream_id):
        self.update_stream(stream_id, access_status="public")

    def set_thumbnail(self, stream_id, image_path):
        return self._request(
            "POST", "video/%s/thumbnail/" % stream_id, params={"client": "vulp"},
            files={"file": ("cover.jpg", image_path, "image/jpeg")})

    def enable_permanent_key(self, stream_id, retry=True):
        self._ensure_loaded()
        resp = self._http.request(
            "POST", STUDIO_API + "v1/video/stream/%s/permkey/" % stream_id,
            json_body={"is_active": True}, headers=self._headers(write=True))
        if resp.status_code in (401, 403):
            if retry and self._refresh():
                return self.enable_permanent_key(stream_id, retry=False)
            raise SessionExpired("сессия RUTUBE недействительна")
        if not resp.ok:
            raise RutubeError("permkey: HTTP %d" % resp.status_code)

    @staticmethod
    def stream_credentials(stream):
        servers = stream.get("input_servers") or {}
        server = servers.get("primary") or "rtmp://rtmp-lb-b.dth.rutube.ru/live_push"
        key = stream.get("input_key_gen")
        if not key:
            raise RutubeError("у карточки нет ключа потока (input_key_gen)")
        return server, key


class RutubePlatform:
    name = "rutube"

    def __init__(self, client=None):
        self.client = client or RutubeLive()

    def create_broadcast(self, template, when):
        settings = template["rutube"]
        category_id = settings.get("category_id") or self.client.category_id("Религия")
        stream_id = self.client.create_stream(
            format_title(template, when), when, category_id,
            description=template["common"].get("description", ""))
        try:
            self.client.enable_permanent_key(stream_id)
        except Exception as exc:  # noqa: BLE001 — карточка уже создана, ID сохраняем
            print("RUTUBE: предупреждение — постоянный ключ не привязан (%s)" % str(exc)[:120])
        cover = template["common"].get("cover", "")
        if cover and not os.path.isabs(cover):
            cover = os.path.join(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__))), cover)
        if cover and os.path.exists(cover):
            for _ in range(2):
                try:
                    self.client.set_thumbnail(stream_id, cover)
                    break
                except Exception as exc:  # noqa: BLE001 — обложка не блокирует карточку
                    print("RUTUBE: предупреждение — обложка не установлена (%s)" % str(exc)[:120])
        return BroadcastInfo(self.name, stream_id,
                             "https://studio.rutube.ru/stream/" + stream_id, True)

    def credentials(self, broadcast_id):
        return self.client.stream_credentials(self.client.get_stream(broadcast_id))

    def go_live(self, broadcast_id):
        self.client.go_live(broadcast_id)


def _attach_rutube_tab(wb):
    try:
        tabs = wb.call("list_browser_tabs").get("tabs", [])
    except Exception:
        tabs = []
    hit = next((t for t in tabs if "rutube.ru" in (t.get("url") or "")), None)
    if hit is not None:
        wb.call("attach_tab", {"tabId": hit["tabId"]})
        return
    wb.ensure_browser()
    tab_id = wb.open_window(STUDIO_ORIGIN + "/")
    if tab_id:
        wb.call("attach_tab", {"tabId": tab_id})


def capture_session(session_path=SESSION_PATH):
    """Захватить куки studio.rutube.ru из браузера через WebBridge."""
    import wb

    wb.ensure_daemon()
    _attach_rutube_tab(wb)
    data = wb.call("cdp", {"method": "Network.getAllCookies", "params": {}})
    cookies = [
        {k: c.get(k) for k in ("name", "value", "domain", "path", "expires",
                               "httpOnly", "secure")}
        for c in data.get("cookies", []) if "rutube.ru" in c.get("domain", "")
    ]
    if not any(c["name"] == "refreshToken" for c in cookies):
        raise SessionExpired("в браузере нет куки refreshToken — войдите в studio.rutube.ru")
    payload = {"user_agent": wb.evaluate("navigator.userAgent") or DEFAULT_UA,
               "captured_at": time.time(), "cookies": cookies}
    os.makedirs(os.path.dirname(session_path), exist_ok=True)
    with open(session_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=1)
    print("сессия RUTUBE сохранена")


def main():
    parser = argparse.ArgumentParser(description="RUTUBE Studio live API")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("capture-session", help="обновить сессию из браузера через WebBridge")
    sub.add_parser("categories", help="список категорий")
    args = parser.parse_args()
    if args.cmd == "capture-session":
        capture_session()
        return 0
    print(json.dumps(RutubeLive().categories(), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
