# -*- coding: utf-8 -*-
"""Минимальный клиент локального демона Kimi WebBridge (127.0.0.1:10086).

Используется для управления реальным Chrome с выполненными входами.
Только стандартная библиотека. Все секреты (ключи) передаются в памяти
и никуда не логируются в открытом виде.
"""
import json
import os
import subprocess
import time
import urllib.error
import urllib.request

DAEMON = "http://127.0.0.1:10086/command"
SESSION = "streamplanner"
WEBBRIDGE_EXE = os.path.join(os.environ.get("USERPROFILE", ""), ".kimi-webbridge", "bin", "kimi-webbridge.exe")

# не даём консольным окнам служебных утилит мелькать при вызове из окна
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class WebBridgeError(RuntimeError):
    pass


def _post(payload):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        DAEMON, data=body, headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        result = json.loads(response.read().decode("utf-8"))
    if not result.get("ok"):
        raise WebBridgeError(str(result.get("error")))
    return result.get("data", {})


RETRYABLE_ACTIONS = frozenset({
    "attach_tab", "find", "list_browser_tabs", "list_tabs", "screenshot",
})


def call(action, args=None):
    for attempt in range(4):
        try:
            return _post({"action": action, "args": args or {}, "session": SESSION})
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as exc:
            temporary = (not isinstance(exc, urllib.error.HTTPError)
                         or exc.code in (502, 503, 504))
            if action not in RETRYABLE_ACTIONS or not temporary or attempt == 3:
                raise
            time.sleep(2 ** attempt)


def ensure_daemon():
    try:
        call("list_tabs")
        return
    except Exception:
        pass
    if not os.path.exists(WEBBRIDGE_EXE):
        raise WebBridgeError("демон WebBridge не найден: " + WEBBRIDGE_EXE)
    subprocess.run([WEBBRIDGE_EXE, "start"], capture_output=True, timeout=30,
                   creationflags=_NO_WINDOW)
    for _ in range(20):
        time.sleep(1)
        try:
            call("list_tabs")
            return
        except Exception:
            continue
    raise WebBridgeError("демон WebBridge не запустился")


def ensure_chrome():
    out = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq chrome.exe"],
        capture_output=True, text=True, encoding="mbcs", errors="replace",
        creationflags=_NO_WINDOW,
    )
    if "chrome.exe" in (out.stdout or ""):
        return
    subprocess.Popen(["cmd", "/c", "start", "chrome"], close_fds=True,
                     creationflags=_NO_WINDOW)
    for _ in range(30):
        time.sleep(1)
        out = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq chrome.exe"],
            capture_output=True, text=True, encoding="mbcs", errors="replace",
            creationflags=_NO_WINDOW,
        )
        if "chrome.exe" in (out.stdout or ""):
            return


def navigate(url, new_tab=False):
    args = {"url": url}
    if new_tab:
        args["newTab"] = True
        args["group_title"] = "Служебные"
    return call("navigate", args)


def open_window(url):
    """Открыть URL в новой вкладке текущего окна Chrome."""
    for attempt in range(4):
        try:
            data = navigate(url, new_tab=True)
            time.sleep(3)
            return data.get("tabId")
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as exc:
            temporary = (not isinstance(exc, urllib.error.HTTPError)
                         or exc.code in (502, 503, 504))
            if not temporary:
                raise
            time.sleep(2 ** attempt)
            tabs = call("list_browser_tabs").get("tabs", [])
            hit = next((t for t in tabs if t.get("url", "").startswith(url.rstrip("/"))), None)
            if hit:
                call("attach_tab", {"tabId": hit["tabId"]})
                time.sleep(3)
                return hit["tabId"]
            if attempt == 3:
                raise


def evaluate(code):
    data = call("evaluate", {"code": code})
    return data.get("value")
