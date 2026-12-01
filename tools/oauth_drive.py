# -*- coding: utf-8 -*-
"""Одноразовый помощник: доводит YouTube OAuth до конца.

Сервер на 127.0.0.1:53123 принимает callback; браузером (WebBridge) проходит
экраны согласия до тех пор, пока клиент не активируется (до 2 часов).
Запускается из корня проекта: python tools/oauth_drive.py
"""
import json
import os
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

from youtube_oauth import YouTubeOAuth, SCOPE  # noqa: E402
import wb  # noqa: E402

TOKEN_PATH = os.path.join(os.environ["LOCALAPPDATA"], "StreamPlanner", "youtube-token.json")
PORT = 53123
TARGET_ACCOUNT = "cerkovlipeck@gmail.com"

result = {}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        result.update(urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query))
        self.send_response(200)
        self.end_headers()
        self.wfile.write("OK".encode())

    def log_message(self, *a):
        pass


server = HTTPServer(("127.0.0.1", PORT), Handler)
threading.Thread(target=lambda: server.serve_forever(poll_interval=1), daemon=True).start()

oauth = YouTubeOAuth()
client = oauth._client()
URL = (client["auth_uri"] + "?" + urllib.parse.urlencode({
    "client_id": client["client_id"], "redirect_uri": "http://127.0.0.1:%d" % PORT,
    "response_type": "code", "scope": SCOPE,
    "access_type": "offline", "prompt": "consent",
}))


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def tab_url(pred):
    try:
        tabs = wb.call("list_tabs").get("tabs", [])
    except Exception:
        return None
    for t in tabs:
        u = t.get("url") or ""
        if pred(u):
            return t
    return None


def attach(tab):
    wb.call("attach_tab", {"tabId": tab["tabId"]})
    time.sleep(1.5)


def click_js(js):
    try:
        return wb.evaluate(js)
    except Exception as exc:
        return "js-error: %s" % str(exc)[:80]


ATTACH_EMAIL_JS = r'''(() => {
  const els = [...document.querySelectorAll('div[role="link"], a, li, [data-identifier]')];
  const target = els.find(e => (e.getAttribute('data-identifier') || e.innerText || '').includes('__EMAIL__'));
  if (target) { target.click(); return 'clicked account'; }
  const emails = [...document.querySelectorAll('*')].filter(e => e.childElementCount === 0 && (e.textContent || '').trim() === '__EMAIL__');
  if (emails.length) { let n = emails[0]; for (let i = 0; i < 5 && n; i++) { if (n.getAttribute && (n.getAttribute('role') === 'link' || n.tagName === 'A')) { n.click(); return 'clicked (parent)'; } n = n.parentElement; } emails[0].click(); return 'clicked text'; }
  return 'account not on page';
})()'''.replace("__EMAIL__", TARGET_ACCOUNT)

ADVANCED_JS = r'''(() => {
  const all = [...document.querySelectorAll('a, button, [role="link"], [role="button"]')];
  const pick = (re) => all.find(e => re.test(e.innerText || ''));
  let el = pick(/Advanced|Настройки безопасности/i);
  if (el) { el.click(); return 'advanced clicked'; }
  el = pick(/Go to .* \(unsafe\)|Перейти к .* \(небезопасно\)/i);
  if (el) { el.click(); return 'go-to-app clicked'; }
  el = pick(/^(Continue|Продолжить)$/i);
  if (el) { el.click(); return 'continue clicked'; }
  el = pick(/^(Allow|Разрешить)$/i);
  if (el) { el.click(); return 'allow clicked'; }
  return 'nothing to click: ' + document.body.innerText.replace(/\s+/g, ' ').slice(0, 120);
})()'''

deadline = time.time() + 2 * 3600
attempt = 0
state_note = ""
while time.time() < deadline:
    if os.path.exists(TOKEN_PATH):
        log("токен уже сохранён — выход")
        break
    if "code" not in result:
        attempt += 1
        tab = tab_url(lambda u: "accounts.google.com" in u and "oauth/error" not in u)
        if tab is None or state_note == "need-fresh-nav":
            log("попытка %d: открываю OAuth URL" % attempt)
            try:
                wb.navigate(URL, new_tab=(tab is None))
            except Exception as exc:
                log("navigate: %s" % str(exc)[:80])
            state_note = ""
            time.sleep(45)
            continue
        attach(tab)
        body = click_js("JSON.stringify(document.body.innerText.replace(/\\s+/g,' ').slice(0, 300))")
        log("страница: %s" % str(body)[:220])
        if TARGET_ACCOUNT in str(body) and "signin/identifier" not in (tab.get("url") or "") \
                and "oauth/authorize" not in (tab.get("url") or ""):
            log(click_js(ATTACH_EMAIL_JS))
            time.sleep(8)
            continue
        out = click_js(ADVANCED_JS)
        log("клик: %s" % str(out)[:160])
        if str(out).startswith("nothing to click"):
            state_note = "need-fresh-nav"
            time.sleep(60)
        time.sleep(10)
        continue
    # код получен — меняем на токен
    log("код получен, обмен...")
    response = oauth.http.post(client["token_uri"], data={
        "client_id": client["client_id"], "client_secret": client["client_secret"],
        "code": result["code"][0], "grant_type": "authorization_code",
        "redirect_uri": "http://127.0.0.1:%d" % PORT}, timeout=30)
    if response.status_code != 200:
        log("обмен не удался: %s %s" % (response.status_code, response.text[:150]))
        result.clear()
        time.sleep(30)
        continue
    token = response.json()
    if "refresh_token" not in token:
        log("refresh_token НЕ получен: %s" % list(token.keys()))
        break
    token["expires_at"] = time.time() + int(token.get("expires_in", 3600))
    oauth._save(token)
    log("ТОКЕН СОХРАНЁН (refresh_token получен)")
    break
else:
    log("время вышло, токен не получен")

server.shutdown()
