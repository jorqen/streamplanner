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
