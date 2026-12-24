# -*- coding: utf-8 -*-
"""Сверка и запись RTMP-ключей выводов OBS в конфигах профиля.

Единственная операция — подмена ключей, если они не совпадают. Если OBS открыт,
он штатно закрывается (WM_CLOSE) и запускается заново, чтобы плагин не
перезаписал конфиг из памяти. Вещанием и сценами программа не управляет.
"""
import ctypes
import json
import os
import subprocess
import time
import urllib.parse

OBS_EXE = r"C:\Program Files\obs-studio\bin\64bit\obs64.exe"
OBS_PROFILE = "Трансляции"
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _same_output(name, actual_pair, expected_pair):
    if actual_pair is None:
        return False
    if name.lower() == "rutube":
        return (actual_pair[1] == expected_pair[1]
                and (urllib.parse.urlparse(actual_pair[0]).hostname or "").endswith(".rutube.ru")
                and (urllib.parse.urlparse(expected_pair[0]).hostname or "").endswith(".rutube.ru"))
    return actual_pair == expected_pair


def _obs_running():
    result = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq obs64.exe"],
        capture_output=True, text=True, encoding="mbcs", errors="replace",
        timeout=30, creationflags=_NO_WINDOW)
    return "obs64.exe" in (result.stdout or "")


def _obs_pids():
    result = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq obs64.exe", "/FO", "CSV", "/NH"],
        capture_output=True, text=True, encoding="mbcs", errors="replace",
        timeout=30, creationflags=_NO_WINDOW)
    pids = []
    for line in (result.stdout or "").splitlines():
        parts = [part.strip('"') for part in line.split('","')]
        if len(parts) > 1 and parts[0].lower() == "obs64.exe":
            try:
                pids.append(int(parts[1]))
            except ValueError:
                pass
    return pids


def _pick_obs_window(windows):
    for hwnd, title in windows:
        if title.startswith("OBS"):
            return hwnd
    return windows[0][0] if windows else None


def _close_obs():
    pids = _obs_pids()
    hwnd = _pick_obs_window(_obs_windows(pids)) if pids else None
    if hwnd:
        ctypes.windll.user32.SendMessageW(hwnd, 0x0010, 0, 0)
    elif pids:
        subprocess.run(["taskkill", "/PID", str(pids[0])],
                       capture_output=True, timeout=30, creationflags=_NO_WINDOW)
    else:
        raise RuntimeError("не найдено окно OBS для закрытия")
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if not _obs_running():
            return
        time.sleep(1)
    raise RuntimeError("OBS не закрылся за 30 секунд; конфиг не изменён")


def _obs_windows(pids):
    user32 = ctypes.windll.user32
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def callback(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        pid = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in pids:
            length = user32.GetWindowTextLengthW(hwnd)
            buffer = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buffer, length + 1)
            found.append((hwnd, buffer.value))
        return True

    user32.EnumWindows(callback, 0)
    return found


def _launch_obs(profile):
    subprocess.Popen([OBS_EXE, "--profile", profile],
                     cwd=os.path.dirname(OBS_EXE), close_fds=True)


def _load_json(path):
    with open(path, encoding="utf-8-sig") as handle:
        return json.load(handle)


def _config_paths(profile, appdata):
    base = appdata or os.environ.get("APPDATA", "")
    directory = os.path.join(base, "obs-studio", "basic", "profiles", profile)
    return os.path.join(directory, "obs-multi-rtmp.json"), os.path.join(directory, "service.json")


def current_keys(profile=OBS_PROFILE, appdata=None):
    """Текущие (server, key) выводов профиля: {имя_lower: (server, key)}."""
    current = {}
    multi_path, service_path = _config_paths(profile, appdata)
    if os.path.exists(service_path):
        settings = _load_json(service_path).get("settings") or {}
        if settings.get("server") or settings.get("key"):
            current["youtube"] = (settings.get("server", ""), settings.get("key", ""))
    if os.path.exists(multi_path):
        for target in _load_json(multi_path).get("targets", []):
            name = (target.get("name") or "").lower()
            params = target.get("service-param") or {}
            if name:
                current[name] = (params.get("server", ""), params.get("key", ""))
    return current


def update_targets(expected, profile=OBS_PROFILE, appdata=None, running_check=None,
                   close_obs=None, launch_obs=None):
    """Записать ключи в выводы профиля, только если они изменились.

    YouTube — штатный вывод (service.json), VK и RUTUBE — выводы
    obs-multi-rtmp по имени (id вывода сохраняется). Возвращает
    {имя: "unchanged" | "updated" | "missing"}."""
    running_check = running_check or _obs_running
    close_obs = close_obs or _close_obs
    launch_obs = launch_obs or _launch_obs
    multi_path, service_path = _config_paths(profile, appdata)
    multi = _load_json(multi_path) if os.path.exists(multi_path) else None
    service = _load_json(service_path) if os.path.exists(service_path) else None

    results = {}
    changed = {}
    for name, (server, key) in expected.items():
        if name.lower() == "youtube":
            if service is None:
                service = {"type": "rtmp_custom", "settings": {}}
            settings = service.setdefault("settings", {})
            if _same_output(name, (settings.get("server", ""), settings.get("key", "")),
                            (server, key)):
                results[name] = "unchanged"
            else:
                service.setdefault("type", "rtmp_custom")
                settings.update({"server": server, "key": key, "use_auth": False})
                results[name] = "updated"
                changed[service_path] = service
            continue
        targets = [t for t in (multi or {}).get("targets", [])
                   if name.lower() in (t.get("name") or "").lower()]
        if not targets:
            results[name] = "missing"
            continue
        current = targets[0].get("service-param") or {}
        if _same_output(name, (current.get("server", ""), current.get("key", "")),
                        (server, key)):
            results[name] = "unchanged"
            continue
        for target in targets:
            target.setdefault("service-param", {})
            target["service-param"].update({"server": server, "key": key, "use_auth": False})
        results[name] = "updated"
        changed[multi_path] = multi

    if not changed:
        return results
    was_running = running_check()
    if was_running:
        close_obs()
    try:
        for path, data in changed.items():
            temporary = path + ".tmp"
            with open(temporary, "w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False, indent=1)
            os.replace(temporary, path)
    finally:
        if was_running:
            launch_obs(profile)
    return results


def describe_keys(written):
    """Краткий текст результата сверки ключей для окна."""
    updated = [name for name, state in written.items() if state == "updated"]
    missing = [name for name, state in written.items() if state == "missing"]
    parts = []
    if updated:
        parts.append("ключи обновлены (%s)" % ", ".join(updated))
    unchanged = [name for name, state in written.items() if state == "unchanged"]
    if unchanged:
        parts.append("ключи совпадают (%s)" % ", ".join(unchanged))
    if missing:
        parts.append("нет вывода в профиле: " + ", ".join(missing))
    return "; ".join(parts) or "ключи не проверялись"
