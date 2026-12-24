# -*- coding: utf-8 -*-
"""StreamPlanner: создание трансляций по JSON-шаблону через API платформ.

Команда create:
  1. Создаёт карточки YouTube, VK и RUTUBE (или берёт уже сохранённые ID на
     это же время из app-state.json) — только по API.
  2. Сохраняет ID в app-state.json (в браузере страницы открываются только по
     явному флагу --open-studio).
  3. При необходимости обновляет ключи OBS и ставит разовую задачу планировщика,
     которая в назначенное время запустит streamplanner_golive.py.

Журнал: logs/streamplanner-setup.log.
"""
import argparse
import datetime
import json
import os
import subprocess
import sys
import tempfile
import webbrowser

import obs_targets
import streamplanner_templates

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(ROOT, "streamplanner-config.json")
STATE_PATH = os.path.join(
    os.environ.get("LOCALAPPDATA", ""), "StreamPlanner", "app-state.json")
LOG_DIR = os.path.join(ROOT, "logs")
LOG_PATH = os.path.join(LOG_DIR, "streamplanner-setup.log")

PLAN_LIMIT_DAYS = 90
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
PLATFORM_ORDER = ("youtube", "vk", "rutube")
STATUS_PREFIX = "@@STATUS@@ "


def log(message):
    os.makedirs(LOG_DIR, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with open(LOG_PATH, "a", encoding="utf-8") as fh:
        fh.write("%s %s\n" % (stamp, message))


def emit(message):
    print(message, flush=True)
    log(message)


def status_event(step, **fields):
    if os.environ.get("STREAMPLANNER_STATUS") != "1":
        return
    payload = {"step": step}
    payload.update(fields)
    print(STATUS_PREFIX + json.dumps(payload, ensure_ascii=False), flush=True)


def _platform_progress(name, state, payload=None):
    if state == "start":
        status_event("platform", platform=name, state="start")
    elif state == "done":
        status_event("platform", platform=name, state="done",
                     created=payload.created, url=payload.admin_url)
    else:
        status_event("platform", platform=name, state="error",
                     message=str(payload))
        log("%s: ОШИБКА — %s" % (name, payload))


def build_platforms():
    from youtube_live import YouTubePlatform
    from vk_live import VKPlatform
    from rutube_live import RutubePlatform

    return {
        "youtube": YouTubePlatform(),
        "vk": VKPlatform(),
        "rutube": RutubePlatform(),
    }


def _xml_escape(text):
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def build_golive_task_xml(when, task_name):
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
        '    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>\n'
        '    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>\n'
        '    <ExecutionTimeLimit>PT5M</ExecutionTimeLimit>\n'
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
    task_name = task_name or "StreamPlanner-GoLive-" + when.strftime("%Y%m%d-%H%M")
    xml = build_golive_task_xml(when, task_name)
    fd, tmp_path = tempfile.mkstemp(suffix=".xml", prefix="streamplanner-task-")
    try:
        with os.fdopen(fd, "w", encoding="utf-16") as handle:
            handle.write(xml)
        result = runner(["schtasks", "/Create", "/TN", task_name,
                         "/XML", tmp_path, "/F"],
                        capture_output=True, timeout=30,
                        creationflags=_NO_WINDOW)
    finally:
        os.unlink(tmp_path)
    if result.returncode != 0:
        details = (result.stdout or result.stderr or b"")
        if isinstance(details, bytes):
            details = details.decode("mbcs", errors="replace")
        raise RuntimeError("не удалось создать задачу автозапуска: " + details.strip())
    return task_name


def open_stream_cards(results, opener=webbrowser.open_new_tab):
    for name in PLATFORM_ORDER:
        info = results.get(name)
        if info is not None:
            opener(info.admin_url)


def load_existing_event(path, template_id, when):
    """Уже созданные карточки для этого шаблона и времени (если есть)."""
    from streamplanner_core import BroadcastInfo
    try:
        with open(path, encoding="utf-8") as handle:
            state = json.load(handle)
    except FileNotFoundError:
        return {}
    except ValueError as exc:
        raise RuntimeError("Файл состояния повреждён (%s); восстановите его перед созданием" % path) from exc
    for item in state.get("events", []):
        if item.get("template_id") == template_id and item.get("when") == when.isoformat():
            return {name: BroadcastInfo(**info)
                    for name, info in (item.get("platforms") or {}).items()}
    return {}


def save_event(path, template_id, when, results):
    """Атомарно записать карточки события, не затирая ранее сохранённые."""
    try:
        with open(path, encoding="utf-8") as handle:
            state = json.load(handle)
    except FileNotFoundError:
        state = {}
    except ValueError as exc:
        raise RuntimeError("Файл состояния повреждён (%s); сохраните резервную копию" % path) from exc
    platforms = {name: vars(info) for name, info in results.items()}
    merged_events = []
    replaced = False
    for item in state.get("events", []):
        if item.get("template_id") == template_id and item.get("when") == when.isoformat():
            merged = dict(item.get("platforms") or {})
            merged.update(platforms)
            merged_events.append({"template_id": template_id, "when": when.isoformat(),
                                  "platforms": merged})
            replaced = True
        else:
            merged_events.append(item)
    if not replaced:
        merged_events.append({"template_id": template_id, "when": when.isoformat(),
                              "platforms": platforms})
    state.update({"events": merged_events, "last_template": template_id,
                  "last_when": when.isoformat()})
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temporary = path + ".tmp"
    with open(temporary, "w", encoding="utf-8") as handle:
        json.dump(state, handle, ensure_ascii=False, indent=2)
    os.replace(temporary, path)


def run_create(args):
    from streamplanner_core import create_broadcasts, friendly_error, platform_title

    when = datetime.datetime.strptime(args.when, "%Y-%m-%d %H:%M")
    if when <= datetime.datetime.now():
        emit("ОШИБКА: время должно быть в будущем")
        status_event("finish", ok=False, message="Время должно быть в будущем.")
        return 1
    if when > datetime.datetime.now() + datetime.timedelta(days=PLAN_LIMIT_DAYS):
        emit("ОШИБКА: планировать можно не дальше %d дней вперёд" % PLAN_LIMIT_DAYS)
        status_event("finish", ok=False,
                     message="Планировать можно не дальше %d дней вперёд." % PLAN_LIMIT_DAYS)
        return 1

    log("=== Создание трансляций: шаблон «%s», %s ==="
        % (args.template, when.strftime("%d.%m.%Y %H:%M")))
    template = streamplanner_templates.get_template(
        streamplanner_templates.load_config(CONFIG_PATH), args.template)
    platforms = build_platforms()
    existing = load_existing_event(STATE_PATH, args.template, when)
    results, errors = create_broadcasts(
        platforms, template, when, existing=existing, on_progress=_platform_progress)

    for name, info in results.items():
        emit("%s: карточка %s — %s"
             % (name.capitalize(), "создана" if info.created else "уже была", info.admin_url))
    for name, err in errors.items():
        emit("%s: ОШИБКА — %s" % (name.capitalize(), friendly_error(name, err)))

    if results:
        save_event(STATE_PATH, args.template, when, results)
        if getattr(args, "open_studio", False):
            try:
                open_stream_cards(results)
            except Exception as exc:
                emit("Предупреждение: страницы студий не открылись — %s" % exc)

    status_event("obs", state="start")
    try:
        expected = {}
        for name in PLATFORM_ORDER:
            if name in results:
                server, key = platforms[name].credentials(results[name].broadcast_id)
                if server and key:
                    obs_name = "VK" if name == "vk" else platform_title(name)
                    expected[obs_name] = (server, key)
        detail = "ключи не проверялись (карточек нет)"
        if expected:
            written = obs_targets.update_targets(expected)
            detail = obs_targets.describe_keys(written)
            emit("OBS: %s" % detail)
        status_event("obs", state="done", message=detail)
    except Exception as exc:
        emit("OBS: предупреждение — ключи не обновлены (%s)" % exc)
        status_event("obs", state="error", message="Ключи OBS не обновлены: %s" % exc)

    status_event("task", state="start")
    try:
        task_name = schedule_golive(when)
        emit("Эфир запланирован на %s (%s)" % (when.strftime("%d.%m.%Y %H:%M"), task_name))
        status_event("task", state="done",
                     message="вывод в эфир в %s" % when.strftime("%H:%M"))
    except Exception as exc:
        emit("ОШИБКА планирования автозапуска — %s" % exc)
        status_event("task", state="error", message="Задача автозапуска не создана: %s" % exc)

    if errors:
        status_event("finish", ok=False,
                     message="Часть карточек не создана (%s). Повторный запуск создаст "
                             "только недостающие." % ", ".join(errors))
        return 1
    status_event("finish", ok=True,
                 message="Готово. В день эфира запустите вещание в OBS — "
                         "в назначенное время программа отправит запрос старта.")
    return 0


def main():
    parser = argparse.ArgumentParser(description="StreamPlanner: создание трансляций по шаблонам")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("create", help="создать карточки и задачу автозапуска")
    p.add_argument("--template", required=True)
    p.add_argument("--when", required=True, help='дата/время "YYYY-MM-DD HH:MM"')
    p.add_argument("--open-studio", action="store_true",
                   help="открыть страницы студий в браузере (по умолчанию не открываются)")
    args = parser.parse_args()
    return run_create(args)


if __name__ == "__main__":
    sys.exit(main())
