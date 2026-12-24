# -*- coding: utf-8 -*-
"""Прямой вывод трансляций в эфир в назначенное время.

Запускается разовой задачей Windows Task Scheduler, созданной кнопкой
«Создать трансляции». Берёт ID карточек из app-state.json и отправляет один
API-запрос старта на каждую площадку (ретраи внутри http_api — до 10 с).
После успешного запуска задача самоудаляется.

Запуск: python streamplanner_golive.py --when "YYYY-MM-DD HH:MM" [--task-name "..."]
"""
import argparse
import datetime
import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG_PATH = os.path.join(ROOT, "logs", "streamplanner-golive.log")
STATE_PATH = os.path.join(
    os.environ.get("LOCALAPPDATA", ""), "StreamPlanner", "app-state.json")
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def log(message):
    os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    with open(LOG_PATH, "a", encoding="utf-8") as fh:
        fh.write("%s %s\n" % (stamp, message))
    print(stamp, message)


def load_event(when):
    """Id карточек из app-state.json для времени начала when (±60 с)."""
    try:
        with open(STATE_PATH, encoding="utf-8") as fh:
            state = json.load(fh)
    except (OSError, ValueError):
        return {}
    for event in state.get("events", []):
        try:
            saved = datetime.datetime.fromisoformat(event.get("when", ""))
        except ValueError:
            continue
        if abs((saved - when).total_seconds()) <= 60:
            return {name: info.get("broadcast_id") or ""
                    for name, info in (event.get("platforms") or {}).items()}
    return {}


def run_golive(when):
    event = load_event(when)
    if not event:
        log("Нет созданных карточек на %s" % when.strftime("%d.%m.%Y %H:%M"))
        return False
    from youtube_live import YouTubePlatform
    from vk_live import VKPlatform
    from rutube_live import RutubePlatform

    builders = {"vk": VKPlatform, "rutube": RutubePlatform, "youtube": YouTubePlatform}
    ok = True
    for name, factory in builders.items():
        broadcast_id = event.get(name)
        if not broadcast_id:
            continue
        try:
            factory().go_live(broadcast_id)
            log("%s: запрос вывода в эфир выполнен" % name.capitalize())
        except Exception as exc:  # noqa: BLE001 — пробуем остальные площадки
            ok = False
            log("%s: НЕ ГОТОВ — %s" % (name.capitalize(), exc))
    return ok


def main():
    return main_args(sys.argv[1:])


def main_args(argv):
    parser = argparse.ArgumentParser(description="Вывод трансляций в эфир")
    parser.add_argument("--when", help='время начала "YYYY-MM-DD HH:MM"')
    parser.add_argument("--task-name", help="имя своей разовой задачи (самоудаление)")
    args = parser.parse_args(argv)

    if args.when:
        when = datetime.datetime.strptime(args.when, "%Y-%m-%d %H:%M")
    else:
        try:
            with open(STATE_PATH, encoding="utf-8") as fh:
                when = datetime.datetime.fromisoformat(json.load(fh).get("last_when", ""))
        except (OSError, ValueError):
            when = None
        if when is None or abs((when - datetime.datetime.now()).total_seconds()) > 1800:
            print("Нет подготовленной трансляции на текущее время.")
            return 1

    log("=== Вывод в эфир: %s ===" % when.strftime("%d.%m.%Y %H:%M"))
    ok = run_golive(when)
    stale = datetime.datetime.now() > when + datetime.timedelta(minutes=15)
    if args.task_name and (ok or stale):
        subprocess.run(["schtasks", "/Delete", "/TN", args.task_name, "/F"],
                       capture_output=True, timeout=30, creationflags=_NO_WINDOW)
        log("задача «%s» удалена (ok=%s, stale=%s)" % (args.task_name, ok, stale))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
