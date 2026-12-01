# -*- coding: utf-8 -*-
"""Разовый эксперимент: нативный старт YouTube и VK по расписанию.

Гипотезы (по указанию пользователя, 24.11):
- YouTube: карточка с enableAutoStart=false и АКТИВНЫМ потоком сама
  переходит ready -> live в scheduledStartTime (нужно наблюдение 15+ минут,
  а не 2, как в первом прогоне).
- VK: use_stream_preview_mode=true БЛОКИРУЕТ нативный автостарт; карточка
  с preview=false и planned_at держит поток приватно до времени и сама
  выходит в эфир.

Создаёт скрытые тестовые карточки (по ссылке), гонит поток из тестового
профиля OBS, пишет переходы состояний до when+20 минут, останавливает поток,
наблюдает завершение ещё 20 минут, всё удаляет.
"""
import datetime
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

import streamplanner_templates  # noqa: E402
import vk_live  # noqa: E402
from youtube_live import YouTubePlatform  # noqa: E402
from vk_live import VKPlatform  # noqa: E402
from streamplanner_check import ObsTestBroadcast  # noqa: E402


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def main():
    when = datetime.datetime.now() + datetime.timedelta(minutes=20)
    when = when.replace(second=0, microsecond=0)
    config = streamplanner_templates.load_config()
    base = streamplanner_templates.get_template(config, "sunday")

    yt_template = dict(base)  # auto_start остаётся False (дефолт шаблона)
    vk_template = dict(base)
    vk_template["vk"] = dict(base["vk"], preview=False)  # гипотеза: preview блокирует автостарт

    yt = YouTubePlatform()
    vk = VKPlatform()
    obs = ObsTestBroadcast()
    created = {}
    try:
        created["youtube"] = yt.ensure_broadcast(yt_template, when, test=True)
        log("YT карточка: %s (auto_start=False)" % created["youtube"].broadcast_id)
        created["vk"] = vk.ensure_broadcast(vk_template, when, test=True)
        log("VK карточка: %s (preview=False, planned_at=%s)"
            % (created["vk"].broadcast_id, when.strftime("%H:%M")))
        obs.configure_targets({"VK": vk.credentials(created["vk"].broadcast_id)})
        obs.start_test_stream()
        log("поток запущен; эфир назначен на %s" % when.strftime("%H:%M"))

        # наблюдение до when + 20 минут
        vk_client = vk.client
        channel, slot = created["vk"].broadcast_id.split("/", 1)
        last = {}
        deadline = time.time() + (when - datetime.datetime.now()).total_seconds() + 1200
        both_live_at = None
        while time.time() < deadline:
            try:
                ystate = yt.get_broadcast(created["youtube"].broadcast_id)
                ysnap = "preview=%s live=%s" % (ystate.preview, ystate.live)
            except Exception as exc:
                ysnap = "ошибка: %s" % str(exc)[:60]
            try:
                s = vk_client.get_stream(channel, slot)
                st = (s.get("data", s).get("streamSlot") or {})
                vsnap = "online=%s inPreview=%s" % (st.get("isOnline"), st.get("isInPreviewMode"))
            except Exception as exc:
                vsnap = "ошибка: %s" % str(exc)[:60]
            snap = {"youtube": ysnap, "vk": vsnap}
            for name, val in snap.items():
                if last.get(name) != val:
                    log("%s: %s" % (name, val))
            last = snap
            y_live = "live=True" in ysnap
            v_live = "inPreview=False" in vsnap and "online=True" in vsnap
            if y_live and v_live:
                both_live_at = datetime.datetime.now()
                log("ОБЕ платформы в эфире")
                break
            time.sleep(15)

        obs.stop_test_stream()
        log("поток остановлен; наблюдаю завершение 20 минут...")
        deadline = time.time() + 1200
        while time.time() < deadline:
            try:
                ystate = yt.get_broadcast(created["youtube"].broadcast_id)
                ysnap = "preview=%s live=%s finished=%s rec=%s" % (
                    ystate.preview, ystate.live, ystate.finished, bool(ystate.recording_url))
            except Exception as exc:
                ysnap = "ошибка: %s" % str(exc)[:60]
            try:
                s = vk_client.get_stream(channel, slot)
                st = (s.get("data", s).get("streamSlot") or {})
                vsnap = "online=%s inPreview=%s state=%s" % (
                    st.get("isOnline"), st.get("isInPreviewMode"),
                    st.get("state") or st.get("status"))
            except Exception as exc:
                vsnap = "ошибка: %s" % str(exc)[:60]
            snap = {"youtube": ysnap, "vk": vsnap}
            for name, val in snap.items():
                if last.get(name) != val:
                    log("%s: %s" % (name, val))
            last = snap
            time.sleep(30)
        return 0
    finally:
        obs.restore_after_test()
        for name, info in created.items():
            try:
                (yt if name == "youtube" else vk).delete_broadcast(info.broadcast_id)
                log("%s: карточка удалена" % name)
            except Exception as exc:
                log("%s: удаление — %s" % (name, str(exc)[:80]))


if __name__ == "__main__":
    sys.exit(main())
