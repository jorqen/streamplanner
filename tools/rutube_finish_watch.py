# -*- coding: utf-8 -*-
"""Разовый наблюдатель: поведение RUTUBE после обрыва потока.

Создаёт тестовую карточку (только по ссылке), гонит поток из тестового
профиля OBS, ждёт нативного эфира, останавливает поток и до 90 минут
фиксирует переходы stream_status/access_status. Карточка удаляется.
"""
import datetime
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

import streamplanner_templates  # noqa: E402
from rutube_live import RutubePlatform  # noqa: E402
from streamplanner_check import ObsTestBroadcast  # noqa: E402


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def main():
    when = datetime.datetime.now() + datetime.timedelta(minutes=25)
    when = when.replace(second=0, microsecond=0)
    config = streamplanner_templates.load_config()
    template = streamplanner_templates.get_template(config, "sunday")
    template = dict(template)
    template["rutube"] = dict(template["rutube"], auto_start=True)

    platform = RutubePlatform()
    obs = ObsTestBroadcast()
    info = None
    try:
        info = platform.ensure_broadcast(template, when, test=True)
        log("карточка создана, эфир назначен на %s" % when.strftime("%H:%M"))
        obs.configure_targets({"RUTUBE": platform.credentials(info.broadcast_id)})
        obs.start_test_stream()
        log("поток запущен")

        # ждём нативного эфира
        deadline = time.time() + (when - datetime.datetime.now()).total_seconds() + 600
        while time.time() < deadline:
            state = platform.get_broadcast(info.broadcast_id)
            if state.live:
                log("ЭФИР начался нативно")
                break
            time.sleep(15)
        else:
            log("эфир не начался — стоп")
            return 1
        time.sleep(60)
        obs.stop_test_stream()
        log("поток остановлен, наблюдаю завершение...")

        # наблюдаем переходы до 90 минут
        deadline = time.time() + 5400
        last = None
        while time.time() < deadline:
            stream = platform.client.get_stream(info.broadcast_id)
            snapshot = (stream.get("stream_status"), stream.get("access_status"),
                        stream.get("save_stream"))
            if snapshot != last:
                log("состояние: stream_status=%s access_status=%s save_stream=%s" % snapshot)
                last = snapshot
            if snapshot[0] == "done":
                log("ЗАВЕРШЕНО нативно (done)")
                rec = platform.get_broadcast(info.broadcast_id)
                log("recording_url: %s" % ("есть" if rec.recording_url else "пока нет"))
                return 0
            time.sleep(120)
        log("за 90 минут done не наступил")
        return 1
    finally:
        obs.restore_after_test()
        if info:
            try:
                platform.delete_broadcast(info.broadcast_id)
                log("карточка удалена")
            except Exception as exc:
                log("удаление: %s" % str(exc)[:100])


if __name__ == "__main__":
    sys.exit(main())
