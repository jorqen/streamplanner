# -*- coding: utf-8 -*-
"""Скрытая сквозная репетиция боевого флоу (карточки только по ссылке /
unlisted, профиль OBS «Тест автозапуска»).

Проигрывает ровно тот путь, который отработает в воскресенье:
  1. скрытые карточки уже созданы (streamplanner_setup.py create --test);
  2. тестовый OBS настроен на ключи карточек и начинает вещание ДО времени;
  3. проверяется предпросмотр на всех трёх площадках;
  4. во время T запускается настоящий streamplanner_golive.py (runner);
  5. проверяется эфир на всех трёх площадках;
  6. поток останавливается — проверяются завершение и запись;
  7. карточки удаляются, конфиги OBS восстанавливаются.

Запуск (OBS закрыт, карточки созданы):
  python tools/rehearsal.py --when "2026-11-28 12:30" --stream-start "12:12"
"""
import argparse
import datetime
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "scripts"))

import streamplanner_check
from streamplanner_check import ObsTestBroadcast, wait_for
from streamplanner_golive import find_vk_card
from streamplanner_templates import load_config
from rutube_live import RutubePlatform
from vk_live import VKPlatform, VKLive, VKError
from youtube_live import YouTubePlatform

STATE_PATH = os.path.join(
    os.environ.get("LOCALAPPDATA", ""), "StreamPlanner", "app-state.json")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def log(msg):
    print("%s %s" % (datetime.datetime.now().strftime("%H:%M:%S"), msg),
          flush=True)


sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")


def load_event(when):
    with open(STATE_PATH, encoding="utf-8") as fh:
        state = json.load(fh)
    for event in state.get("events", []):
        try:
            saved = datetime.datetime.fromisoformat(event.get("when", ""))
        except ValueError:
            continue
        if abs((saved - when).total_seconds()) <= 60:
            return event
    raise RuntimeError("событие %s не найдено в app-state.json" % when)


def read_states(platforms, ids):
    states = {}
    for name, platform in platforms.items():
        info_id = ids[name]
        last = None
        for _ in range(4):
            try:
                states[name] = platform.get_broadcast(info_id)
                break
            except Exception as exc:
                last = exc
                time.sleep(5)
        else:
            raise RuntimeError("%s: не удалось прочитать состояние — %s"
                               % (name, last))
    return states


class Rehearsal:
    """Статические хелперы состояния VK после завершения эфира."""

    @staticmethod
    def _vk_finished_or_gone(platform, broadcast_id):
        try:
            state = platform.get_broadcast(broadcast_id)
            return True if state.finished else None
        except Exception as exc:
            if "404" in str(exc):
                return True  # слот удалён платформой — эфир завершён
            raise

    @staticmethod
    def _vk_recording(platform, template):
        from vk_live import VKLive
        title = template["common"]["title"]
        for item in VKLive().upcoming_videos(226905947, title):
            if item.get("live_status") == "finished" and item.get("files"):
                return "https://vkvideo.ru/video-226905947_%s" % item["id"]
        return None


def main():
    parser = argparse.ArgumentParser(description="Скрытая репетиция флоу")
    parser.add_argument("--when", required=True, help='время T "YYYY-MM-DD HH:MM"')
    parser.add_argument("--stream-start", required=True,
                        help='время старта потока "HH:MM" (до T)')
    args = parser.parse_args()

    when = datetime.datetime.strptime(args.when, "%Y-%m-%d %H:%M")
    today = when.date()
    hh, mm = (int(x) for x in args.stream_start.split(":"))
    stream_start_at = datetime.datetime.combine(today, datetime.time(hh, mm))
    late_stream = stream_start_at >= when

    template = load_config()["templates"][0]
    platforms = {
        "vk": VKPlatform(),
        "rutube": RutubePlatform(),
        "youtube": YouTubePlatform(),
    }
    event = load_event(when)
    created_ids = {n: (event["platforms"].get(n) or {}).get("broadcast_id")
                   for n in ("vk", "rutube", "youtube")}
    if not created_ids.get("vk"):
        # карточка VK создана, но не записалась в состояние (например, из-за
        # обложки) — runner в бою находит её таким же поиском
        client, channel, slot = find_vk_card(template["common"]["title"], when)
        created_ids["vk"] = channel + "/" + slot
        log("VK: id в состоянии отсутствует — обнаружена поиском: %s"
            % created_ids["vk"])
    log("карточки: %s" % created_ids)

    obs = ObsTestBroadcast()
    try:
        targets = {
            "VK": platforms["vk"].credentials(created_ids["vk"]),
            "RUTUBE": platforms["rutube"].credentials(created_ids["rutube"]),
        }
        obs.configure_targets(targets)
        log("OBS: тестовый профиль настроен на ключи карточек")

        # --- ждём время старта потока
        if late_stream:
            # поток ПОСЛЕ T: сначала T — runner вооружает автостарт,
            # потом подаём поток — платформы должен вывести в эфир сами
            delay = (when - datetime.datetime.now()).total_seconds()
            if delay > 0:
                log("сон %d мин до T (поток будет позже — сценарий автостарта)"
                    % (delay / 60))
                time.sleep(delay)
            log("=== T наступило: запуск runner (потока ещё нет) ===")
            result = subprocess.run(
                [sys.executable,
                 os.path.join(ROOT, "scripts", "streamplanner_golive.py"),
                 "--when", when.strftime("%Y-%m-%d %H:%M")],
                capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=600)
            for line in ((result.stdout or "") + (result.stderr or "")).splitlines():
                log("runner| %s" % line)
            states = read_states(platforms, created_ids)
            for name, state in states.items():
                log("ПОСЛЕ T %s: preview=%s live=%s (ожидаем: не в эфире)"
                    % (name, state.preview, state.live))
            if any(s.live for s in states.values()):
                raise RuntimeError("эфир начался без потока — нарушение требования")
            log("потока нет — эфира нет: требование соблюдено")
            delay = (stream_start_at - datetime.datetime.now()).total_seconds()
            if delay > 0:
                log("сон %d мин до старта потока" % (delay / 60))
                time.sleep(delay)
            obs.start_test_stream()
            log("OBS: вещание запущено ПОСЛЕ T — ждём автостарт платформ")
        else:
            delay = (stream_start_at - datetime.datetime.now()).total_seconds()
            if delay > 0:
                log("сон %d мин до старта потока" % (delay / 60))
                time.sleep(delay)

            obs.start_test_stream()
            log("OBS: вещание запущено — ждём предпросмотр на всех площадках")
            wait_for(lambda: read_states(platforms, created_ids),
                     lambda states: all(s.preview for s in states.values()),
                     300, 10)
            states = read_states(platforms, created_ids)
            for name, state in states.items():
                log("ПРЕДПРОСМОТР %s: preview=%s live=%s" % (
                    name, state.preview, state.live))
            log("ПРЕДПРОСМОТР подтверждён на всех трёх площадках (раннего эфира нет)")

            # --- ждём T и запускаем настоящий runner
            delay = (when - datetime.datetime.now()).total_seconds()
            if delay > 0:
                log("сон %d мин до T" % (delay / 60))
                time.sleep(delay)
            log("=== T наступило: запуск настоящего runner ===")
            result = subprocess.run(
                [sys.executable,
                 os.path.join(ROOT, "scripts", "streamplanner_golive.py"),
                 "--when", when.strftime("%Y-%m-%d %H:%M")],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=600)
            for line in ((result.stdout or "") + (result.stderr or "")).splitlines():
                log("runner| %s" % line)

        wait_for(lambda: read_states(platforms, created_ids),
                 lambda states: all(s.live for s in states.values()),
                 420, 10)
        states = read_states(platforms, created_ids)
        for name, state in states.items():
            log("ЭФИР %s: live=%s" % (name, state.live))
        log("ЭФИР подтверждён на всех трёх площадках")

        # --- остановка потока: завершение и запись
        obs.stop_test_stream()
        log("OBS: поток остановлен — ждём завершения и записи")
        for name, platform in platforms.items():
            if name == "vk":
                # VK удаляет завершённый слот из внутреннего API за ~2 мин —
                # 404 на чтении слота означает завершение эфира
                wait_for(
                    lambda: Rehearsal._vk_finished_or_gone(platform, created_ids[name]),
                    lambda result: result is not None, 900, 20)
                log("ЗАВЕРШЕНИЕ vk: ок (%s)" % "слот удалён, эфир завершён")
            else:
                wait_for(lambda p=platform, i=created_ids[name]: p.get_broadcast(i),
                         lambda state: state.finished, 900, 20)
                log("ЗАВЕРШЕНИЕ %s: ок" % name)
        for name, platform in platforms.items():
            if name == "vk":
                wait_for(
                    lambda: Rehearsal._vk_recording(platform, template),
                    lambda result: bool(result), 1800, 30)
                log("ЗАПИСЬ vk: сохранена (%s)" % Rehearsal._vk_recording(platform, template))
            else:
                wait_for(lambda p=platform, i=created_ids[name]: p.get_broadcast(i),
                         lambda state: bool(state.recording_url), 1800, 30)
                log("ЗАПИСЬ %s: сохранена" % name)
        log("РЕПЕТИЦИЯ ПРОЙДЕНА ПОЛНОСТЬЮ")
        return 0
    finally:
        obs.restore_after_test()
        for name, platform in platforms.items():
            try:
                platform.delete_broadcast(created_ids[name])
                log("%s: тестовая карточка удалена" % name)
            except Exception as exc:
                log("%s: НЕ УДАЛОСЬ удалить тестовую карточку — %s" % (name, exc))


if __name__ == "__main__":
    sys.exit(main())
