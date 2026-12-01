# -*- coding: utf-8 -*-
"""Локальный OAuth 2.0 для официального YouTube Data API v3.

Клиент и токены хранятся только в %LOCALAPPDATA%/StreamPlanner/.
Секреты никуда не печатаются.
"""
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
