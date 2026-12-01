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
    subprocess.run([WEBBRIDGE_EXE, "start"], capture_output=True, timeout=30)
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
    )
    if "chrome.exe" in (out.stdout or ""):
        return
    subprocess.Popen(["cmd", "/c", "start", "chrome"], close_fds=True)
    for _ in range(30):
        time.sleep(1)
        out = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq chrome.exe"],
            capture_output=True, text=True, encoding="mbcs", errors="replace",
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


def open_stream_cards(urls):
    """Закрыть служебную группу и открыть итоговые карточки без группы.
    close_session сохраняет borrowed-вкладки пользователя."""
    call("close_session")
    for url in urls:
        subprocess.Popen(["cmd", "/c", "start", "chrome", url.replace("&", "^&")],
                         close_fds=True)
        time.sleep(1)
    return set(urls)


def render():
    """Принудительный рендер текущей вкладки (фоновые вкладки не монтируют
    порталы/диалоги, пока к ним не обратиться)."""
    try:
        call("screenshot", {"format": "jpeg", "quality": 60})
    except Exception:
        pass


def evaluate(code):
    data = call("evaluate", {"code": code})
    return data.get("value")


def focus_tab():
    """Эмуляция фокуса для фоновой вкладки (требуется для доверенных CDP-кликов)."""
    call("cdp", {"method": "Page.bringToFront", "params": {}})


def blur_tab():
    call("cdp", {"method": "Emulation.setFocusEmulationEnabled", "params": {"enabled": False}})


def _key_payload(key, code, vk, text):
    return {
        "type": "keyDown", "key": key, "code": code,
        "text": text, "windowsVirtualKeyCode": vk,
    }


def type_digits(digits):
    """Ввод цифр клавиатурными событиями (type-ahead в списках vkui)."""
    table = {str(i): ("Digit%d" % i, 0x30 + i) for i in range(10)}
    for ch in digits:
        code, vk = table[ch]
        call("cdp", {"method": "Input.dispatchKeyEvent", "params": _key_payload(ch, code, vk, ch)})
        time.sleep(0.15)
        call("cdp", {"method": "Input.dispatchKeyEvent", "params": {
            "type": "keyUp", "key": ch, "code": code, "windowsVirtualKeyCode": vk}})
        time.sleep(0.15)
    call("cdp", {"method": "Input.dispatchKeyEvent", "params": _key_payload("Enter", "Enter", 13, "")})
    time.sleep(0.2)
    call("cdp", {"method": "Input.dispatchKeyEvent", "params": {
        "type": "keyUp", "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13}})


def cdp_click(x, y):
    """Доверенный клик реальной кнопкой мыши по координатам viewport."""
    call("cdp", {"method": "Input.dispatchMouseEvent",
                 "params": {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1}})
    time.sleep(0.15)
    call("cdp", {"method": "Input.dispatchMouseEvent",
                 "params": {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1}})


def click_ref(selector):
    return call("click", {"selector": selector})


def fill(selector, value):
    return call("fill", {"selector": selector, "value": value})


def upload(selector, files):
    return call("upload", {"selector": selector, "files": files})


def find(query):
    data = call("find", {"query": query})
    return data.get("matches", [])


def screenshot(name="debug"):
    data = call("screenshot", {"format": "jpeg", "quality": 75})
    return data.get("path")


# --- вспомогательные сценарии evaluate (возвращают координаты центров элементов) ---

JS_LEAF_BY_TEXT = """(txt) => {
  const out = [];
  for (const e of document.querySelectorAll('*')) {
    if (e.children.length) continue;
    const t = (e.textContent || '').trim();
    if (t !== txt) continue;
    const r = e.getBoundingClientRect();
    if (!r.width || !r.height) continue;
    out.push({x: Math.round(r.x + r.width/2), y: Math.round(r.y + r.height/2)});
  }
  return out;
}"""


def leaf_positions(text):
    code = "(() => { const f = %s; return JSON.stringify(f(%s)); })()" % (
        JS_LEAF_BY_TEXT, json.dumps(text, ensure_ascii=False))
    raw = evaluate(code)
    return json.loads(raw) if isinstance(raw, str) else (raw or [])


def cdp_click_leaf(text, occurrence=0):
    """Доверенный CDP-клик по координатам leaf-элемента (нужен для элементов,
    открывающих меню по pointer-событиям)."""
    render()
    positions = leaf_positions(text)
    if not positions:
        raise WebBridgeError("элемент не найден: " + text)
    pos = positions[min(occurrence, len(positions) - 1)]
    cdp_click(pos["x"], pos["y"])


def click_leaf(text, occurrence=0, offset_y=0, do_render=True):
    """Клик по текстовому элементу: сначала DOM-клик (надёжен для порталов
    React/vkui), при неудаче — доверенный CDP-клик по координатам."""
    if do_render:
        render()
    dom_js = """(() => {
      const els = [...document.querySelectorAll('*')].filter(
        e => !e.children.length && e.offsetParent && (e.textContent || '').trim() === %s);
      if (!els.length) return 'not found';
      const t = els[%d];
      t.click();
      return 'clicked';
    })()""" % (json.dumps(text, ensure_ascii=False), occurrence)
    for _ in range(3):
        if evaluate(dom_js) == "clicked":
            return
        time.sleep(0.8)
    positions = leaf_positions(text)
    if not positions:
        raise WebBridgeError("элемент не найден: " + text)
    pos = positions[min(occurrence, len(positions) - 1)]
    cdp_click(pos["x"], pos["y"] + offset_y)


def set_input_value(selector_js_expr, value):
    """React-совместимая установка значения поля. selector_js_expr — выражение, дающее input."""
    code = """(() => {
      const el = %s;
      if (!el) return 'not found';
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
      el.focus();
      setter.call(el, %s);
      el.dispatchEvent(new Event('input', {bubbles: true}));
      el.dispatchEvent(new Event('change', {bubbles: true}));
      el.blur();
      return el.value;
    })()""" % (selector_js_expr, json.dumps(value, ensure_ascii=False))
    return evaluate(code)
