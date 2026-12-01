# -*- coding: utf-8 -*-
"""StreamPlanner: CLI создания трансляций по шаблонам.

Создаёт (или находит уже созданные) карточки YouTube, VK и RUTUBE через
единый интерфейс адаптеров. VK и RUTUBE выходят в эфир сами по расписанию
(нативные механизмы платформ), YouTube — официальный Data API v3: после
создания карточек регистрируется разовая задача планировщика, которая в
назначенное время запускает streamplanner_golive.py (самоудаляется после
выполнения). С OBS программа не работает: вещание пользователь запускает
сам.

Команды:
  python streamplanner_setup.py create --template sunday --when "2026-11-29 10:00" [--test]
  python streamplanner_setup.py export --template sunday \
      --youtube-source ID --vk-source ID --rutube-source ID   (только чтение)

Секреты и ключи в вывод не попадают; сессии VK/RUTUBE обновляются сами
(при недействительности — команды vk_live.py capture-tokens и
rutube_live.py capture-session). Журнал: logs/ рядом с проектом.
"""
import argparse
import copy
import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile
import webbrowser

import requests

import obs_targets
import streamplanner_templates
import vk_live

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(ROOT, "streamplanner-config.json")
STATE_PATH = os.path.join(
    os.environ.get("LOCALAPPDATA", ""), "StreamPlanner", "app-state.json")
LOG_DIR = os.path.join(ROOT, "logs")
LOG_PATH = os.path.join(LOG_DIR, "streamplanner-setup.log")

PLAN_LIMIT_DAYS = 90

PLATFORM_ORDER = ("youtube", "vk", "rutube")


def log(message):
    os.makedirs(LOG_DIR, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with open(LOG_PATH, "a", encoding="utf-8") as fh:
        fh.write("%s %s\n" % (stamp, message))


def _xml_escape(text):
    return (text.replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;"))


def build_golive_task_xml(when, task_name):
    """XML разовой задачи вывода в эфир. StartWhenAvailable — догонит
    пропущенный запуск после перезагрузки ПК; WakeToRun — разбудит ПК из
    сна (не из гибернации/выключения)."""
    script = os.path.join(ROOT, "scripts", "streamplanner_golive.py")
    arguments = '"%s" --when "%s" --task-name "%s"' % (
        script, when.strftime("%Y-%m-%d %H:%M"), task_name)
    return (
        '<?xml version="1.0" encoding="UTF-16"?>\n'
        '<Task version="1.4" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">\n'
        '  <RegistrationInfo>\n'
        '    <Author>StreamPlanner</Author>\n'
        '    <Description>Разовый вывод трансляций в эфир (самоудаляется)</Description>\n'
        '  </RegistrationInfo>\n'
        '  <Triggers>\n'
        '    <TimeTrigger>\n'
        '      <Repetition>\n'
        '        <Interval>PT1M</Interval>\n'
        '        <Duration>PT10M</Duration>\n'
        '        <StopAtDurationEnd>true</StopAtDurationEnd>\n'
        '      </Repetition>\n'
        '      <StartBoundary>%s</StartBoundary>\n'
        '      <Enabled>true</Enabled>\n'
        '    </TimeTrigger>\n'
        '  </Triggers>\n'
        '  <Principals>\n'
        '    <Principal id="Author">\n'
        '      <LogonType>InteractiveToken</LogonType>\n'
        '      <RunLevel>LeastPrivilege</RunLevel>\n'
        '    </Principal>\n'
        '  </Principals>\n'
        '  <Settings>\n'
        '    <StartWhenAvailable>true</StartWhenAvailable>\n'
        '    <WakeToRun>true</WakeToRun>\n'
        '    <ExecutionTimeLimit>PT30M</ExecutionTimeLimit>\n'
        '    <Hidden>false</Hidden>\n'
        '  </Settings>\n'
        '  <Actions>\n'
        '    <Exec>\n'
        '      <Command>%s</Command>\n'
        '      <Arguments>%s</Arguments>\n'
        '    </Exec>\n'
        '  </Actions>\n'
        '</Task>\n'
    ) % (when.strftime("%Y-%m-%dT%H:%M:%S"),
         _xml_escape(sys.executable), _xml_escape(arguments))


def schedule_golive(when, task_name=None, runner=subprocess.run):
    """Зарегистрировать разовую задачу вывода в эфир на время when.
    Возвращает имя задачи."""
    task_name = task_name or "StreamPlanner-GoLive-" + when.strftime("%Y%m%d-%H%M")
    xml = build_golive_task_xml(when, task_name)
    fd, tmp_path = tempfile.mkstemp(suffix=".xml", prefix="streamplanner-task-")
    try:
        with os.fdopen(fd, "w", encoding="utf-16") as handle:
            handle.write(xml)
        result = runner(["schtasks", "/Create", "/TN", task_name,
                         "/XML", tmp_path, "/F"],
                        capture_output=True, timeout=30)
    finally:
        os.unlink(tmp_path)
    if result.returncode != 0:
        details = (result.stdout or result.stderr or b"")
        if isinstance(details, bytes):
            details = details.decode("mbcs", errors="replace")
        raise RuntimeError("не удалось создать задачу автозапуска: "
                           + details.strip())
    return task_name


def open_stream_cards(results, opener=webbrowser.open_new_tab):
    """Открыть страницы студии созданных карточек в браузере по умолчанию
    (обычные вкладки, без групп)."""
    for name in PLATFORM_ORDER:
        info = results.get(name)
        if info is not None:
            opener(info.admin_url)


def save_event(path, template_id, when, results):
    try:
        with open(path, encoding="utf-8") as handle:
            state = json.load(handle)
    except (OSError, ValueError):
        state = {}
    event = {
        "template_id": template_id, "when": when.isoformat(),
        "platforms": {name: vars(info) for name, info in results.items()},
    }
    events = [item for item in state.get("events", [])
              if not (item.get("template_id") == template_id
                      and item.get("when") == when.isoformat())]
    events.append(event)
    state.update({"events": events, "last_template": template_id,
                  "last_when": when.isoformat()})
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(state, handle, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------- export

def export_template(template, platforms, source_ids, config_path, backup_dir):
    """Только чтение: собрать записываемые настройки с трёх площадок,
    слить с шаблоном, сохранить локальную обложку и записать конфиг
    (предыдущая версия — в backup_dir). Ничего на платформах не меняет."""
    os.makedirs(backup_dir, exist_ok=True)
    existing = {}
    if os.path.exists(config_path):
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        shutil.copy2(config_path, os.path.join(backup_dir, "config-" + stamp + ".json"))
        with open(config_path, encoding="utf-8") as handle:
            existing = json.load(handle)
    other_templates = [item for item in existing.get("templates", [])
                       if item.get("id") != template["id"]]
    merged = copy.deepcopy(template)
    unsupported = {}
    cover_urls = {}
    for name in ("youtube", "vk", "rutube"):
        exported = copy.deepcopy(platforms[name].export_settings(source_ids[name]))
        cover_urls[name] = exported["common"].pop("cover_url", "")
        merged = streamplanner_templates.merge_export(merged, name, exported)
        unsupported[name] = exported.get("unsupported", [])
    if any(unsupported.values()):
        raise RuntimeError("Неперенесённые поля: " + json.dumps(unsupported, ensure_ascii=False))
    cover_url = cover_urls["youtube"] or cover_urls["vk"] or cover_urls["rutube"]
    if cover_url:
        response = requests.get(cover_url, timeout=60)
        response.raise_for_status()
        content_type = response.headers.get("Content-Type", "").split(";", 1)[0]
        if content_type not in ("image/jpeg", "image/png"):
            raise RuntimeError("Исходная обложка не является JPEG/PNG")
        filename = "sunday-service" if template["id"] == "sunday" else template["id"]
        relative = "assets/" + filename + ".jpg"
        destination = os.path.join(os.path.dirname(config_path), relative)
        os.makedirs(os.path.dirname(destination), exist_ok=True)
        with open(destination, "wb") as handle:
            handle.write(response.content)
        merged["common"]["cover"] = relative
    config = {"version": 2, "templates": other_templates + [merged]}
    with open(config_path, "w", encoding="utf-8") as handle:
        json.dump(config, handle, ensure_ascii=False, indent=2)
    return merged


def run_export(args):
    from youtube_live import YouTubePlatform
    from vk_live import VKPlatform
    from rutube_live import RutubePlatform

    config = streamplanner_templates.load_config()
    template = streamplanner_templates.get_template(config, args.template)
    platforms = {
        "youtube": YouTubePlatform(),
        "vk": VKPlatform(),
        "rutube": RutubePlatform(),
    }
    merged = export_template(
        template, platforms,
        {"youtube": args.youtube_source, "vk": args.vk_source,
         "rutube": args.rutube_source},
        CONFIG_PATH, os.path.join(ROOT, "backup"))
    print("Экспортирован шаблон «%s» (%s): записываемые поля перенесены."
          % (merged.get("name", args.template), args.template))
    return 0


# ---------------------------------------------------------------- create

def build_platforms():
    from streamplanner_core import create_broadcasts  # noqa: F401
    from youtube_live import YouTubePlatform
    from vk_live import VKPlatform
    from rutube_live import RutubePlatform

    return {
        "youtube": YouTubePlatform(),
        "vk": VKPlatform(),
        "rutube": RutubePlatform(),
    }


def run_create(args):
    from streamplanner_core import create_broadcasts

    when = datetime.datetime.strptime(args.when, "%Y-%m-%d %H:%M")
    if when <= datetime.datetime.now():
        print("ОШИБКА: время должно быть в будущем")
        return 1
    if when > datetime.datetime.now() + datetime.timedelta(days=PLAN_LIMIT_DAYS):
        print("ОШИБКА: планировать можно не дальше %d дней вперёд" % PLAN_LIMIT_DAYS)
        return 1
    if when.minute not in (0, 30):
        print("Внимание: RUTUBE в интерфейсе округляет минуты до :00/:30; "
              "время передаётся платформам точно (%s)." % when.strftime("%H:%M"))

    log("=== Создание трансляций: шаблон «%s», %s (test=%s) ==="
        % (args.template, when.strftime("%d.%m.%Y %H:%M"), bool(args.test)))
    config = streamplanner_templates.load_config()
    template = streamplanner_templates.get_template(config, args.template)
    platforms = build_platforms()
    results, errors = create_broadcasts(platforms, template, when, test=args.test)

    for name, info in results.items():
        state = "создана" if info.created else "уже существует"
        print("%s: карточка %s — %s" % (name.capitalize(), state, info.admin_url))
        log("%s: %s (created=%s)" % (name, info.admin_url, info.created))
    for name, err in errors.items():
        print("%s: ОШИБКА — %s" % (name.capitalize(), err))
        log("%s: ОШИБКА — %s" % (name, err))

    if results:
        save_event(STATE_PATH, args.template, when, results)
    if results and not args.test:
        try:
            open_stream_cards(results)
            print("Страницы карточек открыты в браузере по умолчанию")
            log("страницы карточек открыты в браузере")
        except Exception as exc:
            print("Предупреждение: не удалось открыть страницы карточек — %s" % exc)
            log("ПРЕДУПРЕЖДЕНИЕ: открытие страниц карточек — %s" % exc)
    if errors:
        print("Исправьте ошибку и запустите ещё раз (дубликаты не создаются).")
        return 1
    if not args.test and "vk" in results:
        try:
            if results["vk"].broadcast_id == "permanent":
                key_info = vk_live.load_permanent_key()
                status = obs_targets.update_vk_target(key_info["server"],
                                                      key_info["key"])
                if status == "unchanged":
                    print("OBS: вывод VK уже на постоянном ключе (перезапуск не нужен)")
                else:
                    print("OBS: вывод VK переведён на постоянный ключ (OBS перезапущен)")
                log("OBS: постоянный ключ VK (%s)" % status)
            else:
                server, key = platforms["vk"].credentials(results["vk"].broadcast_id)
                obs_targets.update_vk_target(server, key)
                print("OBS: ключ VK обновлён (id вывода сохранён)")
                log("OBS: ключ VK обновлён")
        except Exception as exc:
            print("OBS: ОШИБКА настройки ключа VK — %s" % exc)
            log("OBS: ОШИБКА настройки ключа VK — %s" % exc)
            return 1
    if not args.test:
        try:
            task_name = schedule_golive(when)
            print("Эфир запланирован на %s — задача автозапуска создана (%s)"
                  % (when.strftime("%d.%m.%Y %H:%M"), task_name))
            log("задача автозапуска эфира создана: %s" % task_name)
        except Exception as exc:
            print("ОШИБКА планирования автозапуска эфира — %s" % exc)
            log("ОШИБКА планирования автозапуска — %s" % exc)
            return 1
    return 0


# ---------------------------------------------------------------- main

def main():
    parser = argparse.ArgumentParser(description="StreamPlanner: создание трансляций по шаблонам")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("create", help="создать (или найти) карточки на 3 площадках")
    p.add_argument("--template", required=True)
    p.add_argument("--when", required=True, help='дата/время "YYYY-MM-DD HH:MM"')
    p.add_argument("--test", action="store_true",
                   help="скрытые карточки только по ссылке (для диагностики)")

    p = sub.add_parser("export", help="экспорт настроек карточек в шаблон (только чтение)")
    p.add_argument("--template", required=True)
    p.add_argument("--youtube-source", required=True)
    p.add_argument("--vk-source", required=True)
    p.add_argument("--rutube-source", required=True)

    args = parser.parse_args()
    if args.cmd == "create":
        return run_create(args)
    return run_export(args)


if __name__ == "__main__":
    sys.exit(main())
