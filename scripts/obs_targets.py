# -*- coding: utf-8 -*-
"""Обновление RTMP-выводов OBS с сохранением их идентификаторов."""
import ctypes
import json
import os
import shutil
import subprocess
import time

import obs_stream

OBS_EXE = r"C:\Program Files\obs-studio\bin\64bit\obs64.exe"
WORKING_PROFILE = "Трансляции"


def _obs_running():
    result = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq obs64.exe"],
        capture_output=True, text=True, encoding="mbcs", errors="replace", timeout=30)
    return "obs64.exe" in (result.stdout or "")


def _stream_active():
    cfg = obs_stream.read_plugin_config()
    ws = obs_stream.connect_identified(cfg)
    try:
        data = obs_stream.request(ws, "GetStreamStatus", "obs-targets-status")
        return bool(data.get("outputActive"))
    finally:
        ws.sock.close()


def _close_obs():
    hwnd = ctypes.windll.user32.FindWindowW("OBS Studio", None)
    if not hwnd:
        raise RuntimeError("не найдено окно OBS для корректного закрытия")
    ctypes.windll.user32.SendMessageW(hwnd, 0x0010, 0, 0)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if not _obs_running():
            return
        time.sleep(1)
    raise RuntimeError("OBS не закрылся за 30 секунд; конфиг не изменён")


def _launch_obs(profile):
    subprocess.Popen(
        [OBS_EXE, "--profile", profile],
        cwd=os.path.dirname(OBS_EXE), close_fds=True)


def _config_path(profile, appdata):
    base = appdata or os.environ.get("APPDATA", "")
    return os.path.join(
        base, "obs-studio", "basic", "profiles", profile, "obs-multi-rtmp.json")


def update_vk_target(server, key, profile=WORKING_PROFILE, appdata=None,
                     running_check=None, stream_active_check=None,
                     close_obs=None, launch_obs=None):
    """Записать server/key в вывод VK профиля. Если в конфиге уже точно
    такие же значения — ничего не делает (OBS не перезапускается): это
    штатный путь для постоянного ключа, который не меняется между эфирами.
    OBS корректно закрывается и запускается заново только когда ключ
    действительно сменился и OBS открыт (но не вещает)."""
    running_check = running_check or _obs_running
    stream_active_check = stream_active_check or _stream_active
    close_obs = close_obs or _close_obs
    launch_obs = launch_obs or _launch_obs

    path = _config_path(profile, appdata)
    if not os.path.exists(path):
        raise RuntimeError("не найден конфиг obs-multi-rtmp профиля «%s»" % profile)
    with open(path, encoding="utf-8-sig") as handle:
        config = json.load(handle)
    targets = [t for t in config.get("targets", [])
               if "vk" in (t.get("name") or "").lower()]
    if not targets:
        raise RuntimeError("в профиле «%s» нет вывода VK" % profile)
    current = (targets[0].get("service-param") or {})
    if current.get("server") == server and current.get("key") == key:
        return "unchanged"

    was_running = running_check()
    if was_running and stream_active_check():
        raise RuntimeError("OBS уже вещает — остановите трансляцию перед сменой ключа VK")
    if was_running:
        close_obs()

    backup = path + ".streamplanner-backup"
    try:
        shutil.copy2(path, backup)
        for target in targets:
            target.setdefault("service-param", {})
            target["service-param"].update({
                "server": server, "key": key, "use_auth": False})
        temporary = path + ".tmp"
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(config, handle, ensure_ascii=False, indent=1)
        os.replace(temporary, path)
        os.remove(backup)
    except Exception:
        if os.path.exists(backup):
            shutil.copy2(backup, path)
            os.remove(backup)
        raise
    finally:
        if was_running:
            launch_obs(profile)
    return "updated"
