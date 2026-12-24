# -*- coding: utf-8 -*-
"""Минимальный клиент локального демона Kimi WebBridge.

Работает с любым браузером, в котором подключено расширение Kimi WebBridge
(Chrome, Yandex и др. Chromium-браузеры). Если расширение уже подключено —
браузер принудительно не перезапускается. Иначе запускается браузер из
STREAMPLANNER_BROWSER, %LOCALAPPDATA%/StreamPlanner/browser.json
({"command": "..."}) или браузер по умолчанию.

Только стандартная библиотека. Секреты не логируются в открытом виде.
"""
import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request
import webbrowser
import winreg

DAEMON = "http://127.0.0.1:10086/command"
SESSION = "streamplanner"
WEBBRIDGE_EXE = os.path.join(os.environ.get("USERPROFILE", ""), ".kimi-webbridge", "bin", "kimi-webbridge.exe")
BROWSER_CONFIG_PATH = os.path.join(
    os.environ.get("LOCALAPPDATA", ""), "StreamPlanner", "browser.json"
)

# не даём консольным окнам служебных утилит мелькать при вызове из окна
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class WebBridgeError(RuntimeError):
    pass


def _post(payload):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        DAEMON, data=body, headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise WebBridgeError("HTTP %s от демона WebBridge" % exc.code) from exc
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
        except (urllib.error.URLError, TimeoutError) as exc:
            if action not in RETRYABLE_ACTIONS or attempt == 3:
                raise
            time.sleep(2 ** attempt)
        except WebBridgeError as exc:
            # Временная недоступность демона (HTTP 502/503/504) — повторяем только чтение.
            if action not in RETRYABLE_ACTIONS or not any(c in str(exc) for c in ("502", "503", "504")) or attempt == 3:
                raise
            time.sleep(2 ** attempt)


def _daemon_http_reachable():
    body = json.dumps({"action": "list_tabs", "args": {}, "session": SESSION}).encode("utf-8")
    request = urllib.request.Request(
        DAEMON, data=body, headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=3):
            return True
    except urllib.error.HTTPError:
        return True
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def _refresh_daemon_url():
    global DAEMON
    try:
        out = subprocess.run(
            [WEBBRIDGE_EXE, "status"], capture_output=True, text=True,
            timeout=5, creationflags=_NO_WINDOW,
        )
        addr = (json.loads(out.stdout or "{}") or {}).get("addr")
        if addr:
            DAEMON = "http://%s/command" % addr
    except Exception:
        pass


def ensure_daemon():
    if _daemon_http_reachable():
        return
    _refresh_daemon_url()
    if _daemon_http_reachable():
        return
    if not os.path.exists(WEBBRIDGE_EXE):
        raise WebBridgeError("демон WebBridge не найден: " + WEBBRIDGE_EXE)
    subprocess.run([WEBBRIDGE_EXE, "start"], capture_output=True, timeout=30,
                   creationflags=_NO_WINDOW)
    deadline = time.time() + 20
    while time.time() < deadline:
        if _daemon_http_reachable():
            return
        time.sleep(0.5)
    raise WebBridgeError("демон WebBridge не запустился")


def _exe_from_command(raw):
    raw = (raw or "").strip()
    if not raw:
        return None
    m = re.match(r'^"([^"]+\.exe)"', raw, re.IGNORECASE)
    if m:
        return m.group(1)
    m = re.search(r'([^\s"]+\.exe)', raw, re.IGNORECASE)
    return m.group(1) if m else None


def _command_from_value(value):
    exe = _exe_from_command(value)
    if exe:
        return [exe]
    value = value.strip().strip('"')
    if not value:
        return None
    if os.path.exists(value):
        return [value]
    found = shutil.which(value)
    if found:
        return [found]
    try:
        key_name = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\%s.exe" % value.lower()
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key_name) as key:
            path = winreg.QueryValueEx(key, None)[0]
            if path and os.path.exists(path):
                return [path]
    except OSError:
        pass
    return [value]


def _default_browser_command():
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\http\UserChoice",
        ) as key:
            prog_id = winreg.QueryValueEx(key, "ProgId")[0]
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, prog_id + r"\shell\open\command") as key:
            raw = winreg.QueryValueEx(key, None)[0]
        exe = _exe_from_command(raw)
        return [exe] if exe else None
    except (OSError, IndexError):
        return None


def browser_command():
    """Команда запуска браузера: env -> локальный конфиг -> браузер по умолчанию."""
    env_cmd = os.environ.get("STREAMPLANNER_BROWSER", "").strip()
    if env_cmd:
        return _command_from_value(env_cmd)
    try:
        with open(BROWSER_CONFIG_PATH, encoding="utf-8") as fh:
            cfg = json.load(fh)
        raw = cfg.get("command") or cfg.get("browser")
        if raw:
            return _command_from_value(str(raw))
    except (OSError, ValueError):
        pass
    return _default_browser_command()


def ensure_browser(timeout=30):
    """Обеспечить подключённое к WebBridge расширение в любом подходящем браузере."""
    ensure_daemon()
    try:
        call("list_browser_tabs")
        return True
    except Exception:
        pass
    cmd = browser_command()
    if cmd:
        subprocess.Popen(cmd, close_fds=True, creationflags=_NO_WINDOW)
    else:
        webbrowser.open("about:blank")
    deadline = time.time() + timeout
    while time.time() < deadline:
        time.sleep(1)
        try:
            call("list_browser_tabs")
            return True
        except Exception:
            continue
    raise WebBridgeError(
        "расширение Kimi WebBridge не подключилось в браузере. "
        "Откройте браузер с установленным расширением и войдите в нужный аккаунт."
    )


def ensure_chrome():
    """Совместимость со старыми вызовами: больше не требует именно Chrome."""
    return ensure_browser()


def navigate(url, new_tab=False):
    args = {"url": url}
    if new_tab:
        args["newTab"] = True
        args["group_title"] = "Служебные"
    return call("navigate", args)


def open_window(url):
    """Открыть URL в новой вкладке текущего окна подключённого браузера."""
    for attempt in range(4):
        try:
            data = navigate(url, new_tab=True)
            time.sleep(3)
            return data.get("tabId")
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, WebBridgeError) as exc:
            is_http_temp = isinstance(exc, WebBridgeError) and any(c in str(exc) for c in ("502", "503", "504"))
            temporary = isinstance(exc, (urllib.error.URLError, TimeoutError)) or is_http_temp
            if isinstance(exc, urllib.error.HTTPError):
                temporary = exc.code in (502, 503, 504)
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
