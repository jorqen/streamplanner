# -*- coding: utf-8 -*-
"""Локальный OAuth 2.0 для официального YouTube Data API v3.

Клиент и токены хранятся только в %LOCALAPPDATA%/StreamPlanner/.
Штатный путь — только API: access_token обновляется по refresh_token без
браузера. Повторная авторизация запускается только явно (CLI auth или
allow_browser_reauth=True): в системном браузере вручную или с WebBridge.
"""
import json
import os
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

import http_api

SCOPE = "https://www.googleapis.com/auth/youtube"
BASE_DIR = os.path.join(os.environ.get("LOCALAPPDATA", ""), "StreamPlanner")
CLIENT_PATH = os.path.join(BASE_DIR, "youtube-oauth-client.json")
TOKEN_PATH = os.path.join(BASE_DIR, "youtube-token.json")
AUTH_TIMEOUT = 300

JS_CONSENT_TICK = r"""(hint) => {
  const vis = e => !!(e.offsetWidth || e.offsetHeight);
  const url = location.href;
  if (!/accounts\.google\.com|consent/.test(url)) return 'offsite';
  if ([...document.querySelectorAll('input[type=password]')].some(vis)) return 'password';
  const clickables = [...document.querySelectorAll('button, a, [role=button], [role=link]')].filter(vis);
  const byText = (...texts) => clickables.find(e => {
    const t = (e.textContent || '').trim().toLowerCase();
    return texts.some(x => t.startsWith(x));
  });
  if (url.includes('accountchooser')) {
    const items = [...document.querySelectorAll('[data-identifier]')].filter(vis);
    let target = null;
    if (hint) target = items.find(e =>
      (e.getAttribute('data-identifier') || '').toLowerCase().includes(hint));
    if (!target && items.length === 1) target = items[0];
    if (target) { target.click(); return 'account'; }
    return 'account-manual';
  }
  [...document.querySelectorAll('input[type=checkbox]')]
    .filter(b => vis(b) && !b.checked).forEach(b => b.click());
  const advanced = byText('дополнительно', 'advanced');
  if (advanced) { advanced.click(); return 'advanced'; }
  const unsafe = byText('перейти к streamplanner', 'go to streamplanner');
  if (unsafe) { unsafe.click(); return 'unsafe-link'; }
  const cont = byText('продолжить', 'continue', 'разрешить', 'allow', 'подтвердить');
  if (cont) { cont.click(); return 'continue'; }
  return 'wait';
}"""


class _ConsentDriver:
    def __init__(self, url, hint=""):
        import wb
        wb.ensure_daemon()
        wb.ensure_browser()
        self._wb = wb
        tab_id = wb.open_window(url)
        if tab_id:
            wb.call("attach_tab", {"tabId": tab_id})
        self._hint = hint or ""

    def tick(self):
        try:
            self._wb.evaluate("(%s)(%s)" % (JS_CONSENT_TICK, json.dumps(self._hint)))
        except Exception:
            pass


class YouTubeOAuth:
    def __init__(self, client_path=CLIENT_PATH, token_path=TOKEN_PATH, http=None,
                 allow_browser_reauth=False):
        self.client_path = client_path
        self.token_path = token_path
        self._http = http or http_api
        self.allow_browser_reauth = allow_browser_reauth
        self._reauth_attempted = False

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
        resp = self._http.request("POST", client["token_uri"], form={
            "client_id": client["client_id"],
            "client_secret": client["client_secret"],
            "refresh_token": token["refresh_token"],
            "grant_type": "refresh_token",
        })
        if resp.status_code != 200:
            if self._is_revoked(resp) and self.allow_browser_reauth and self._reauthenticate():
                with open(self.token_path, encoding="utf-8") as handle:
                    return json.load(handle)["access_token"]
            if getattr(self, "_reauth_error", None):
                raise RuntimeError("YouTube OAuth: %s" % self._reauth_error)
            raise RuntimeError("YouTube OAuth: не удалось обновить токен")
        body = resp.json()
        token.update(body)
        token["expires_at"] = time.time() + int(body.get("expires_in", 3600))
        self._save(token)
        return token["access_token"]

    @staticmethod
    def _is_revoked(resp):
        return resp.status_code == 400 and "invalid_grant" in resp.text

    def _reauthenticate(self):
        if not self.allow_browser_reauth:
            return False
        if self._reauth_attempted:
            return False
        self._reauth_attempted = True
        try:
            self.authenticate()
            return True
        except Exception as exc:
            self._reauth_error = str(exc)
            return False

    def _verify_channel(self, client, access_token):
        expected = client.get("channel_id")
        if not expected:
            return
        resp = self._http.request(
            "GET", "https://www.googleapis.com/youtube/v3/channels",
            params={"part": "id", "mine": "true"},
            headers={"Authorization": "Bearer " + access_token})
        items = resp.json().get("items", []) if resp.ok else []
        actual = items[0]["id"] if items else ""
        if actual != expected:
            raise RuntimeError(
                "YouTube OAuth: авторизован не тот аккаунт Google "
                "(канал %s вместо %s)" % (actual or "неизвестен", expected))

    def authenticate(self, assisted=False):
        client = self._client()
        server = HTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
        server.timeout = 2
        redirect = "http://127.0.0.1:%d" % server.server_port
        params = {
            "client_id": client["client_id"], "redirect_uri": redirect,
            "response_type": "code", "scope": SCOPE,
            "access_type": "offline", "prompt": "consent",
        }
        if client.get("account_hint"):
            params["login_hint"] = client["account_hint"]
        url = client["auth_uri"] + "?" + urllib.parse.urlencode(params)
        result = {}

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                result.update(urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query))
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(
                    "<h3>StreamPlanner: вход выполнен, можно закрыть вкладку.</h3>"
                    .encode("utf-8"))

            def log_message(self, *args):
                pass

        server.RequestHandlerClass = Handler
        driver = None
        if assisted:
            try:
                driver = _ConsentDriver(url, client.get("account_hint", ""))
            except Exception:
                driver = None
        if driver is None:
            webbrowser.open(url)
        deadline = time.time() + AUTH_TIMEOUT
        try:
            while "code" not in result and time.time() < deadline:
                server.handle_request()
                if driver is not None and "code" not in result:
                    driver.tick()
        finally:
            server.server_close()
        if "code" not in result:
            raise RuntimeError("YouTube OAuth: код авторизации не получен")
        resp = self._http.request("POST", client["token_uri"], form={
            "client_id": client["client_id"], "client_secret": client["client_secret"],
            "code": result["code"][0], "grant_type": "authorization_code",
            "redirect_uri": redirect,
        })
        if resp.status_code != 200:
            raise RuntimeError("YouTube OAuth: обмен кода не удался")
        token = resp.json()
        if "refresh_token" not in token:
            raise RuntimeError("YouTube OAuth: Google не вернул refresh token")
        self._verify_channel(client, token["access_token"])
        token["expires_at"] = time.time() + int(token.get("expires_in", 3600))
        self._save(token)


if __name__ == "__main__":
    import sys
    if sys.argv[1:] and sys.argv[1] == "auth" and len(sys.argv) <= 3:
        assisted = sys.argv[2:] == ["--assisted"]
        if len(sys.argv) > 2 and not assisted:
            raise SystemExit("Неизвестный флаг: допустим только --assisted")
        YouTubeOAuth().authenticate(assisted=assisted)
        print("YouTube OAuth настроен")
    else:
        raise SystemExit("Использование: python scripts/youtube_oauth.py auth [--assisted]")
