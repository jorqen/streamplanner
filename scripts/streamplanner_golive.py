# -*- coding: utf-8 -*-
"""Вывод трансляций в эфир ровно в заданное время.

Запускает разовая задача планировщика Windows, которую создаёт кнопка
«Создать трансляции» (streamplanner_setup.schedule_golive). С OBS не
работает: вещание пользователь запускает в OBS сам. Работает быстро —
один проход по API платформ, без долгих ожиданий:

- если поток из OBS уже принимается — карточка переводится в эфир немедленно
  (VK — снятие предпросмотра, RUTUBE — access_status=public,
  YouTube — liveBroadcasts.transition через официальный Data API v3);
- если потока ещё нет — платформа ставится в режим автостарта: эфир
  начнётся сам при подаче потока (VK — use_stream_preview_mode=false,
  RUTUBE — нативный push_auto_start уже включён, YouTube —
  enableAutoStart=true). Это надёжнее, чем ждать поток в цикле: опоздание
  потока не ломает эфир, а опоздавший запуск задачи не мешает платформам.

Итог — понятный отчёт; детали — в журнале logs/ рядом с проектом.

Запуск: python streamplanner_golive.py --when "YYYY-MM-DD HH:MM" [--task-name "..."]
"""
import argparse
import datetime
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rutube_live
import vk_live
from youtube_live import YouTubePlatform

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG_DIR = os.path.join(ROOT, "logs")
LOG_PATH = os.path.join(LOG_DIR, "streamplanner-golive.log")
STATE_PATH = os.path.join(
    os.environ.get("LOCALAPPDATA", ""), "StreamPlanner", "app-state.json")

ARMED = "armed"   # эфир начнётся сам при подаче потока
LIVE = "live"     # эфир идёт
FAILED = "failed"


def log(message):
    os.makedirs(LOG_DIR, exist_ok=True)
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    with open(LOG_PATH, "a", encoding="utf-8") as fh:
        fh.write("%s %s\n" % (stamp, message))
    print(stamp, message)


def load_event(when):
    """Id карточек, сохранённые подготовкой (app-state.json), для времени
    начала when (±60 с). Понимает формат events[] от save_event."""
    try:
        with open(STATE_PATH, encoding="utf-8") as fh:
            state = json.load(fh)
    except (OSError, ValueError):
        return None
    best = None
    for event in state.get("events", []):
        try:
            saved = datetime.datetime.fromisoformat(event.get("when", ""))
        except ValueError:
            continue
        if abs((saved - when).total_seconds()) > 60:
            continue
        if best is None or saved > datetime.datetime.fromisoformat(best["when"]):
            best = event
    if best is None:
        return None
    return {name: (info.get("broadcast_id") or "")
            for name, info in (best.get("platforms") or {}).items()}


def find_vk_card(title, when):
    """Поиск VK-карточки по названию и плановому времени (±10 мин)."""
    client = vk_live.VKLive()
    for item in client.upcoming_videos(226905947, title):
        try:
            slot, channel = client.live_info(-226905947, item["id"])
            stream = client.get_stream(channel, slot)
        except vk_live.VKError:
            continue  # завершённая карточка уже удалена из внутреннего API
        planned = ((stream.get("data", stream).get("streamSlot") or {})
                   .get("plannedAt"))
        if planned and abs(planned - when.timestamp()) > 600:
            continue
        return client, channel, slot
    raise RuntimeError("VK: карточка «%s» на %s не найдена"
                       % (title, when.strftime("%d.%m %H:%M")))


def find_rutube_card(title, when):
    rc = rutube_live.RutubeLive()
    for stream in rc.list_streams(statuses=("wait", "actual")):
        if stream.get("title") != title:
            continue
        planned = stream.get("planned_start_time")
        if planned:
            planned_dt = datetime.datetime.fromisoformat(
                planned.replace("Z", "+00:00")).astimezone().replace(tzinfo=None)
            if abs((planned_dt - when).total_seconds()) > 120:
                continue
        return rc, stream["video"]
    raise RuntimeError("RUTUBE: карточка «%s» на %s не найдена"
                       % (title, when.strftime("%d.%m %H:%M")))


def find_youtube_card(title, when):
    yt = YouTubePlatform()
    for item in yt._request("GET", "liveBroadcasts", params={
            "part": "id,snippet,status", "broadcastStatus": "upcoming",
            "broadcastType": "event", "maxResults": 50}).get("items", []):
        snippet = item.get("snippet", {})
        if snippet.get("title") != title:
            continue
        scheduled = snippet.get("scheduledStartTime")
        if scheduled:
            saved = datetime.datetime.fromisoformat(scheduled.replace("Z", "+00:00"))
            if abs((saved.astimezone().replace(tzinfo=None) - when).total_seconds()) > 60:
                continue
        return yt, item["id"]
    raise RuntimeError("YouTube: карточка «%s» на %s не найдена"
                       % (title, when.strftime("%d.%m %H:%M")))


def bring_vk_live(client, channel, slot):
    """VK (одноразовый ключ): эфир сейчас или автостарт при подаче потока.
    Возвращает (статус, сообщение для отчёта)."""
    stream = client.get_stream(channel, slot)
    state = (stream.get("data", stream).get("streamSlot") or {})
    if state.get("isOnline") and not state.get("isInPreviewMode"):
        return LIVE, "в эфире"
    if state.get("isOnline") and state.get("isInPreviewMode"):
        client.go_live(channel, slot)
        check = (client.get_stream(channel, slot)
                 .get("data", {}).get("streamSlot") or {})
        if check.get("isOnline") and not check.get("isInPreviewMode"):
            return LIVE, "переведена в эфир через API"
        return FAILED, ("VK не подтвердил переход в эфир — нажмите "
                        "«Опубликовать» вручную в кабинете VK Video")
    # потока нет — вооружаем автостарт: эфир начнётся сам при подаче потока
    client.update_stream(channel, slot, preview=False)
    return ARMED, ("потока из OBS ещё нет — включён автостарт: эфир начнётся "
                   "сам, как только начнётся вещание в OBS")


def bring_vk_permanent(group_id, title, description, cover):
    """VK (постоянный ключ): трансляцию создаёт сам VK при подаче потока;
    runner находит её и применяет название/описание/обложку через официальный
    API. Пока потока нет — делать нечего: эфир начнётся автоматически."""
    item = vk_live.permanent_live_broadcast(group_id)
    if item is None:
        return ARMED, ("потока по постоянному ключу ещё нет — трансляция "
                       "создастся и выйдет в эфир автоматически при подаче "
                       "потока; метаданные будут применены при следующей "
                       "проверке")
    video_id = item["id"]
    if item.get("title") != title:
        vk_live.edit_broadcast(group_id, video_id, title=title,
                               description=description)
        if cover and os.path.exists(cover):
            vk_live.VKLive().set_thumbnail(group_id, video_id, cover)
        return LIVE, "в эфире (постоянный ключ) — название, описание и обложка применены"
    return LIVE, "в эфире (постоянный ключ)"


def bring_rutube_live(rc, rid):
    """RUTUBE: эфир сейчас или штатный нативный автостарт (push_auto_start
    уже включён при создании карточки)."""
    r = rc.get_stream(rid)
    status = r.get("stream_status")
    if status == "actual" and r.get("access_status") == "public":
        return LIVE, "в эфире"
    if status == "actual":
        rc.start_stream(rid)
        check = rc.get_stream(rid)
        if (check.get("stream_status") == "actual"
                and check.get("access_status") == "public"):
            return LIVE, "переведена в эфир через API"
        return FAILED, "RUTUBE не подтвердил переход в эфир"
    if status == "wait":
        return ARMED, ("потока из OBS ещё нет — автостарт уже включён "
                       "(push_auto_start): эфир начнётся сам при подаче потока")
    return FAILED, "неожиданный статус карточки: %s" % status


def bring_youtube_live(yt, bid):
    """YouTube: эфир сейчас (transition) или автостарт при подаче потока
    (enableAutoStart=true)."""
    item = yt._request("GET", "liveBroadcasts", params={
        "part": "id,status,contentDetails", "id": bid})["items"][0]
    status = item["status"].get("lifeCycleStatus")
    if status in ("live", "liveStarting"):
        return LIVE, "в эфире"
    if status not in ("ready", "testing"):
        return FAILED, ("карточка в статусе %s — переход в эфир невозможен; "
                        "если эфир завершён, создайте трансляции заново" % status)
    stream_id = item["contentDetails"].get("boundStreamId")
    stream = yt._request("GET", "liveStreams", params={
        "part": "id,status", "id": stream_id}) if stream_id else {}
    stream_status = (stream.get("items") or [{}])[0].get("status", {}).get(
        "streamStatus", "missing")
    if stream_status == "active":
        yt.go_live(bid)
        return LIVE, "переведена в эфир через API (Data API v3)"
    # потока нет — вооружаем автостарт
    yt.enable_auto_start(bid)
    return ARMED, ("потока из OBS ещё нет — включён автостарт (enableAutoStart): "
                   "эфир начнётся сам при подаче потока")


def main():
    parser = argparse.ArgumentParser(description="Вывод трансляций в эфир")
    parser.add_argument("--when", help='время начала "YYYY-MM-DD HH:MM" '
                                       '(по умолчанию: ближайшее ±30 мин)')
    parser.add_argument("--task-name", help="имя своей разовой задачи (самоудаление)")
    args = parser.parse_args()

    if args.when:
        when = datetime.datetime.strptime(args.when, "%Y-%m-%d %H:%M")
    else:
        try:
            with open(STATE_PATH, encoding="utf-8") as fh:
                when = datetime.datetime.fromisoformat(json.load(fh).get("last_when", ""))
        except (OSError, ValueError):
            when = None
        if when is None or abs((when - datetime.datetime.now()).total_seconds()) > 1800:
            print("Нет подготовленной трансляции на текущее время — нечего запускать.")
            return 1

    log("=== Вывод в эфир: %s ===" % when.strftime("%d.%m.%Y %H:%M"))
    import streamplanner_templates
    template = streamplanner_templates.load_config()["templates"][0]
    title = template["common"]["title"]
    event = load_event(when) or {}
    failures = []
    report = []
    statuses = []
    vk_mode = template["vk"].get("mode", "one_time")

    # --- VK
    try:
        cover = template["common"].get("cover", "")
        if cover and not os.path.isabs(cover):
            cover = os.path.join(ROOT, cover)
        if vk_mode == "permanent":
            state, detail = bring_vk_permanent(
                int(template["vk"]["group_id"]),
                title, template["common"].get("description", ""), cover)
        elif event.get("vk") and "/" in event["vk"]:
            client = vk_live.VKLive()
            channel, slot = event["vk"].split("/", 1)
            state, detail = bring_vk_live(client, channel, slot)
        else:
            log("VK: id карточки в состоянии не найден — обнаружена поиском")
            client, channel, slot = find_vk_card(title, when)
            state, detail = bring_vk_live(client, channel, slot)
        log("VK: %s" % detail)
        statuses.append(state)
        (failures if state == FAILED else report).append("VK: %s" % detail)
    except Exception as exc:
        log("VK: НЕ ГОТОВ — %s" % exc)
        statuses.append(FAILED)
        failures.append("VK — %s" % exc)

    # --- RUTUBE
    try:
        if event.get("rutube"):
            rc, rid = rutube_live.RutubeLive(), event["rutube"]
        else:
            log("RUTUBE: id карточки в состоянии не найден — обнаружена поиском")
            rc, rid = find_rutube_card(title, when)
        state, detail = bring_rutube_live(rc, rid)
        log("RUTUBE: %s" % detail)
        statuses.append(state)
        (failures if state == FAILED else report).append("RUTUBE: %s" % detail)
    except Exception as exc:
        log("RUTUBE: НЕ ГОТОВ — %s" % exc)
        statuses.append(FAILED)
        failures.append("RUTUBE — %s" % exc)

    # --- YouTube
    try:
        if event.get("youtube"):
            yt, bid = YouTubePlatform(), event["youtube"]
        else:
            log("YouTube: id карточки в состоянии не найден — обнаружена поиском")
            yt, bid = find_youtube_card(title, when)
        state, detail = bring_youtube_live(yt, bid)
        log("YouTube: %s" % detail)
        statuses.append(state)
        (failures if state == FAILED else report).append("YouTube: %s" % detail)
    except Exception as exc:
        log("YouTube: НЕ ГОТОВ — %s" % exc)
        statuses.append(FAILED)
        failures.append("YouTube — %s" % exc)

    # Задача планировщика повторяется каждую минуту 10 минут (см. XML):
    # пока какая-то платформа не в эфире (armed — ждёт поток), задача
    # остаётся и перепроверяет. Когда все в эфире — самоудаляется. Запасной
    # предел: через 15 минут после времени начала удаляется в любом случае.
    stale = datetime.datetime.now() > when + datetime.timedelta(minutes=15)
    done = ARMED not in statuses and FAILED not in statuses
    if args.task_name and (done or stale):
        subprocess.run(["schtasks", "/Delete", "/TN", args.task_name, "/F"],
                       capture_output=True, timeout=30)
        log("задача «%s» удалена (done=%s, stale=%s)" % (args.task_name, done, stale))

    print()
    for line in report:
        print(line)
    if failures:
        print("НЕ ВСЕ ПЛАТФОРМЫ ГОТОВЫ:")
        for item in failures:
            print("  - %s" % item)
        print("Если поток из OBS не запущен — запустите вещание: платформы с "
              "включённым автостартом выйдут в эфир сами.")
        print("Если карточка не найдена или повреждена — создайте трансляции "
              "заново кнопкой «Создать трансляции» (дубликаты не создаются).")
        return 1
    print("Все платформы в эфире или вооружены автостартом.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
